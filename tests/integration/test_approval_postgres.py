"""Approbation signée, et tentatives de la contourner par le code comme par la base."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.authenticator import NOW, PRESENT, VERIFIED, SignedUser, SoftKey
from tests.builders import eur
from tests.conftest import become
from tests.integration.test_decision_postgres import (
    LIMITS,
    REQUEST,
    audit,
    decisions,
    propose,
    ready,
    set_profile,
)
from trading_assistant.approval.adapters.postgres import PostgresApprovalStore
from trading_assistant.approval.domain.signing import Purpose
from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.domain.state import State
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.shared.errors import ApprovalError, HaltedError, ProposalError

__all__ = ["ready"]


def state(connection: Connection, identifier: str) -> State:
    return PostgresProposalStore(connection).get(identifier).state


def add_user(engine: Engine) -> SoftKey:
    with engine.begin() as connection:
        return SignedUser(connection).key


def test_a_signed_approval_is_kept_and_can_be_checked_again(ready: Engine) -> None:
    proposal = propose(ready).record.proposal
    with ready.begin() as connection:
        user = SignedUser(connection)
        user.approve(proposal.id)
        assert state(connection, proposal.id) is State.APPROVED
        (approval,) = PostgresApprovalStore(connection).approvals()
        assert approval.proposal_digest == proposal.digest
        assert user.approvals.verify_all() == 1
        audit(connection, NOW).verify()
        actions = connection.scalars(text("SELECT action FROM audit_log ORDER BY sequence")).all()
        assert actions[-4:] == [
            "PASSKEY_INVITED",
            "PASSKEY_ENROLLED",
            "PROPOSAL_APPROVED",
            "PROPOSAL_STATE_CHANGED",
        ]
        # Une seule approbation par proposition.
        with pytest.raises(ProposalError, match="n'attend pas"):
            user.start(Purpose.APPROVE, proposal.id)
    # Une proposition approuvée reste comptée et s'annule. Son exécution ne s'invente pas.
    assert "R-13" in [r.rule for r in propose(ready).verdict.failures]
    with ready.connect() as connection:
        become(connection, "ta_propose")
        with pytest.raises(DBAPIError, match="aucune exécution enregistrée"):
            connection.exec_driver_sql(
                f"INSERT INTO proposal_event VALUES ('{proposal.id}', 4, 'EXECUTED', 'x', 'x',"
                " now())"
            )
    with ready.begin() as connection:
        become(connection, "ta_approve")
        assert decisions(connection).cancel(proposal.id, "non").state is State.CANCELLED


CHEATS: dict[str, Callable[[SoftKey, str], str]] = {
    "autre site": lambda key, options: key.sign(options, origin="http://localhost:9999"),
    "autre domaine": lambda key, options: key.sign(options, rp_id="exemple.fr"),
    "sans visage ni code": lambda key, options: key.sign(options, flags=PRESENT),
    "sans présence": lambda key, options: key.sign(options, flags=VERIFIED),
    "page intégrée": lambda key, options: key.sign(options, cross=True),
    "autre défi": lambda key, _options: key.sign('{"challenge": "AAAA"}'),
    "autre clé, même nom": lambda key, options: SoftKey(id=key.id).sign(options),
    "clé inconnue": lambda _key, options: SoftKey().sign(options),
    "création au lieu de signature": lambda key, options: key.create(options),
    "illisible": lambda _key, _options: "{",
    "vide": lambda _key, _options: "[]",
    "trop long": lambda _key, _options: "x" * 40_000,
    "sans identifiant": lambda key, options: json.dumps(
        {k: v for k, v in json.loads(key.sign(options)).items() if k != "id"}
    ),
}


@pytest.mark.parametrize("cheat", CHEATS)
def test_a_wrong_answer_approves_nothing(ready: Engine, cheat: str) -> None:
    identifier = propose(ready).record.proposal.id
    with ready.connect() as connection:
        user = SignedUser(connection)
        challenge, options = user.start(Purpose.APPROVE, identifier)
        with pytest.raises(ApprovalError):
            user.approvals.approve(challenge, CHEATS[cheat](user.key, options))
        assert state(connection, identifier) is State.PENDING_APPROVAL


def test_a_signature_serves_once_for_one_object(ready: Engine) -> None:
    first = propose(ready).record.proposal.id
    second = propose(
        ready, replace(REQUEST, symbol="IE00BK5BQT80", quantity="0.1", limit_price="100")
    ).record.proposal.id
    with ready.connect() as connection:
        user = SignedUser(connection)
        store = PostgresApprovalStore(connection)
        challenge, options = user.start(Purpose.APPROVE, first)
        answer = user.key.sign(options)
        for other in (user.approvals.resume, user.approvals.confirm_profile, user.approvals.login):
            with pytest.raises(ApprovalError, match="défi inconnu"):
                other(challenge, answer)
        user.approvals.approve(challenge, answer)
        with pytest.raises(ApprovalError, match="déjà utilisé"):
            user.approvals.approve(challenge, answer)
        # La réponse donnée pour la première proposition ne vaut rien pour la seconde.
        other_challenge, _ = user.start(Purpose.APPROVE, second)
        with pytest.raises(ApprovalError, match="signature refusée"):
            user.approvals.approve(other_challenge, answer)
        assert len(store.approvals()) == 1
        for unknown in ("x", "00000000-0000-4000-8000-000000000000"):
            with pytest.raises(ApprovalError):
                user.approvals.approve(unknown, answer)


def test_a_cloned_key_is_noticed(ready: Engine) -> None:
    with ready.connect() as connection:
        user = SignedUser(connection)
        for _ in range(2):
            challenge, options = user.start(Purpose.LOGIN)
            user.approvals.login(challenge, user.key.sign(options))
        user.key.count = 0
        challenge, options = user.start(Purpose.LOGIN)
        with pytest.raises(ApprovalError, match="signature refusée"):
            user.approvals.login(challenge, user.key.sign(options))


def test_time_runs_out(ready: Engine) -> None:
    identifier = propose(ready).record.proposal.id
    with ready.connect() as connection:
        user = SignedUser(connection)
        challenge, options = user.start(Purpose.APPROVE, identifier)
        answer = user.key.sign(options)
        user.clock.instant = NOW + timedelta(minutes=2)
        with pytest.raises(ApprovalError, match="périmé"):
            user.approvals.approve(challenge, answer)
        # Défi pris juste avant la fin de validité, réponse juste après.
        end = NOW + timedelta(minutes=REQUEST.valid_minutes)
        user.clock.instant = end - timedelta(seconds=10)
        challenge, options = user.start(Purpose.APPROVE, identifier)
        user.clock.instant = end
        with pytest.raises(ApprovalError, match="règles de risque refusent"):
            user.approvals.approve(challenge, user.key.sign(options))


def test_what_changes_after_reading_cancels_the_signature(ready: Engine) -> None:
    identifier = propose(ready).record.proposal.id
    key = add_user(ready)
    with ready.begin() as connection:
        user = SignedUser(connection, key)
        seen = user.approvals.fingerprint(Purpose.APPROVE, identifier)
        challenge, options = user.start(Purpose.APPROVE, identifier)
    set_profile(ready, replace(LIMITS, max_operation_amount=eur("25")))
    with ready.connect() as connection:
        user = SignedUser(connection, key)
        with pytest.raises(ApprovalError, match="a changé"):
            user.approvals.approve(challenge, key.sign(options))
        with pytest.raises(ApprovalError, match="a changé"):
            user.approvals.start_signature(Purpose.APPROVE, identifier, seen)
        # Les nouvelles limites s'appliquent aux propositions déjà en attente.
        with pytest.raises(ApprovalError, match="refusent maintenant : R-01"):
            user.start(Purpose.APPROVE, identifier)


def test_profile_confirmation_is_signed_and_precise(ready: Engine) -> None:
    with ready.connect() as connection:
        user = SignedUser(connection)
        version = wiring.risk_profiles(connection, user.clock, "x").current().version
        user.confirm_profile()
        for wrong, reason in ((version, "a changé"), (version + 1, "déjà confirmé")):
            with pytest.raises(ApprovalError, match=reason):
                user.start(Purpose.CONFIRM_PROFILE, str(wrong))
        # La signature porte sur ces limites : la base refuse d'en confirmer d'autres.
        with pytest.raises(DBAPIError, match="confirmation sans signature"):
            connection.exec_driver_sql(
                "INSERT INTO risk_profile (status, limits, recorded_at, signature_id)"
                " SELECT status, '{}', recorded_at, signature_id FROM risk_profile"
                " WHERE signature_id IS NOT NULL"
            )
    set_profile(ready, replace(LIMITS, min_cash=None))
    with ready.connect() as connection:
        user = SignedUser(connection)
        with pytest.raises(ApprovalError, match="à régler avant : min_cash"):
            user.confirm_profile()


def test_keys_need_an_invitation_then_an_existing_key(ready: Engine) -> None:
    with ready.connect() as connection:
        user = SignedUser(connection)
        first = user.key
        code = user.invite()
        with pytest.raises(ApprovalError, match="clé existante"):
            user.approvals.start_registration(code)
        challenge, options = user.approvals.start_signature(Purpose.ADD_KEY, code)
        user.approvals.authorise_key(challenge, first.sign(options))
        challenge, options = user.approvals.start_registration(code)
        for label in ("", "x" * 61, "a\nb"):
            with pytest.raises(ApprovalError, match="nom de clé"):
                user.approvals.finish_registration(code, challenge, label, "")
        with pytest.raises(ApprovalError, match="déjà enregistrée"):
            user.approvals.finish_registration(code, challenge, "x", first.create(options))
        second = SoftKey()
        for answer in (
            second.create(options, origin="http://localhost:1"),
            second.create(options, flags=PRESENT),
        ):
            with pytest.raises(ApprovalError, match="création de clé refusée"):
                user.approvals.finish_registration(code, challenge, "x", answer)
        user.approvals.finish_registration(code, challenge, "x", second.create(options))
        assert len(user.approvals.active_keys()) == 2
        for used in (code, "inventé"):
            with pytest.raises(ApprovalError, match="invitation"):
                user.approvals.start_registration(used)
        late = user.invite()
        user.clock.instant += timedelta(minutes=10)
        with pytest.raises(ApprovalError, match="invitation"):
            user.approvals.start_registration(late)
        assert user.approvals.verify_all() == 1


def test_an_unauthorised_second_key_is_refused_at_the_last_step(ready: Engine) -> None:
    """Deux invitations ouvertes avant la première clé : la seconde ne passe pas en douce."""
    with ready.connect() as connection:
        user = SignedUser(connection, SoftKey())
        code = user.invite()
        challenge, options = user.approvals.start_registration(code)
        user.enrol()
        with pytest.raises(ApprovalError, match="clé existante"):
            user.approvals.finish_registration(code, challenge, "x", SoftKey().create(options))


def test_a_revoked_key_signs_nothing(ready: Engine) -> None:
    identifier = propose(ready).record.proposal.id
    with ready.connect() as connection:
        user = SignedUser(connection)
        challenge, options = user.start(Purpose.APPROVE, identifier)
        (key,) = user.approvals.active_keys()
        become(connection, "ta_admin")
        keys = wiring.key_administration(connection, user.clock, "test")
        with pytest.raises(ApprovalError, match="raison"):
            keys.revoke(key.id, " ")
        keys.revoke(key.id, "perdue")
        with pytest.raises(ApprovalError, match="déjà révoquée"):
            keys.revoke(key.id, "encore")
        become(connection, "ta_approve")
        with pytest.raises(ApprovalError, match="inconnue ou révoquée"):
            user.approvals.approve(challenge, user.key.sign(options))
        with pytest.raises(ApprovalError, match="aucune clé"):
            user.approvals.start_signature(Purpose.LOGIN, "")
        with pytest.raises(DBAPIError, match="clé révoquée"):
            connection.exec_driver_sql(
                f"INSERT INTO signature VALUES ('{challenge}', '{key.id}', 'x', 9, '{NOW}')"
            )


def test_the_emergency_stop(ready: Engine) -> None:
    first = propose(ready).record.proposal.id
    key = add_user(ready)
    with ready.begin() as connection:
        user = SignedUser(connection, key)
        user.approve(first)
        become(connection, "ta_propose")  # même un agent peut arrêter
        with pytest.raises(ApprovalError, match="raison"):
            user.approvals.halt(" ")
        assert user.approvals.halt("doute") == 1
        assert user.approvals.halt("doute") == 0
        assert state(connection, first) is State.CANCELLED
    with pytest.raises(HaltedError):
        propose(ready)
    with ready.connect() as connection:
        user = SignedUser(connection, key)
        with pytest.raises(HaltedError):
            user.start(Purpose.APPROVE, first)
        with pytest.raises(DBAPIError, match="reprise sans signature"), connection.begin_nested():
            connection.exec_driver_sql(
                "INSERT INTO halt_event (halted, reason, actor, occurred_at, signature_id)"
                f" SELECT false, 'x', 'x', '{NOW}', challenge_id FROM signature"
            )
        user.resume()
        with pytest.raises(ApprovalError, match="aucun arrêt"):
            user.start(Purpose.RESUME, "1")
        connection.commit()
    assert propose(ready).record.state is State.PENDING_APPROVAL


def test_a_stop_during_the_signature_wins(ready: Engine) -> None:
    identifier = propose(ready).record.proposal.id
    with ready.connect() as connection:
        user = SignedUser(connection)
        challenge, options = user.start(Purpose.APPROVE, identifier)
        connection.exec_driver_sql(
            "INSERT INTO halt_event (halted, reason, actor, occurred_at)"
            f" VALUES (true, 'x', 'x', '{NOW}')"
        )
        with pytest.raises(HaltedError):
            user.approvals.approve(challenge, user.key.sign(options))
        with pytest.raises(DBAPIError, match="arrêt d'urgence actif"):
            connection.exec_driver_sql(
                f"INSERT INTO proposal_event VALUES ('{identifier}', 3, 'APPROVED', 'x', 'x',"
                f" '{NOW}')"
            )


APPROVAL = "INSERT INTO approval VALUES ('{id}', '{digest}', {version}, '{signature}', '{now}')"


def test_the_database_refuses_forged_approvals(ready: Engine) -> None:
    proposal = propose(ready).record.proposal
    with ready.begin() as connection:
        user = SignedUser(connection)
        login, options = user.start(Purpose.LOGIN)
        user.approvals.login(login, user.key.sign(options))
        version = wiring.risk_profiles(connection, user.clock, "x").current().version
        values = {"id": proposal.id, "digest": proposal.digest, "version": version, "now": NOW}

    def attempt(role: str, statement: str) -> str:
        with ready.connect() as connection:
            become(connection, role)
            with pytest.raises(DBAPIError) as caught:
                connection.exec_driver_sql(statement)
            return str(caught.value.orig)

    unsigned = "00000000-0000-4000-8000-000000000000"
    for signature in (login, unsigned):
        statement = APPROVAL.format(**values, signature=signature)
        assert "aucune signature pour cette proposition" in attempt("ta_approve", statement)
        for role in ("ta_read", "ta_propose", "ta_worker"):
            assert "permission denied" in attempt(role, statement)
    for role in ("ta_read", "ta_propose", "ta_approve", "ta_worker"):
        assert "permission denied" in attempt(
            role, f"INSERT INTO enrolment VALUES ('{unsigned}', '{'0' * 64}', '{NOW}', now())"
        )
    assert "invitation absente" in attempt(
        "ta_approve",
        f"INSERT INTO credential SELECT '{unsigned}', 'x', 'x', 'x', 0, created_at, enrolment_id,"
        f" '{login}' FROM credential",
    )
    assert "défi inconnu ou périmé" in attempt(
        "ta_approve",
        "INSERT INTO signature SELECT challenge_id, key_id, 'x', 9, signed_at + interval '1 hour'"
        " FROM signature",
    )


def test_a_forged_answer_in_the_database_is_found(ready: Engine) -> None:
    """Le mot de passe de la console permettrait d'écrire une fausse réponse : on la détecte."""
    proposal = propose(ready).record.proposal
    with ready.connect() as connection:
        user = SignedUser(connection)
        challenge, _ = user.start(Purpose.APPROVE, proposal.id)
        connection.exec_driver_sql(
            f"INSERT INTO signature SELECT '{challenge}', id, '{{}}', 1, '{NOW}' FROM credential"
        )
        with pytest.raises(ApprovalError):
            user.approvals.verify_all()


def test_an_approval_moved_to_another_object_is_found(ready: Engine) -> None:
    proposal = propose(ready).record.proposal
    with ready.connect() as connection:
        user = SignedUser(connection)
        user.approve(proposal.id)
        connection.exec_driver_sql("RESET SESSION AUTHORIZATION")
        connection.exec_driver_sql("SET session_replication_role = replica")
        connection.exec_driver_sql("UPDATE approval SET profile_version = profile_version + 1")
        with pytest.raises(ApprovalError, match="sans signature valable"):
            user.approvals.verify_all()


def test_commands(environment: Engine, capsys: pytest.CaptureFixture[str]) -> None:
    def run(*arguments: str) -> tuple[int, str]:
        code = cli.main(arguments)
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    code, output = run("passkey-invite")
    assert code == 0
    secret = output.splitlines()[1]
    assert "http://localhost:8765/enroll" in output
    with environment.connect() as connection:
        stored = connection.scalars(text("SELECT payload::text FROM audit_log")).all()
        assert secret not in "".join(stored)
    add_user(environment)
    listed = run("passkeys")[1]
    assert "| active" in listed
    identifier = listed.split(" | ")[0]
    assert run("passkey-revoke", identifier, "--reason", "perdue")[0] == 0
    assert "| révoquée le" in run("passkeys")[1]
    assert "APPROVAL_REFUSED" in run("passkey-revoke", "x", "--reason", "x")[1]
    assert run("signatures-verify") == (0, "0 signatures vérifiées, toutes valables.\n")
    assert "0 propositions annulées" in run("halt", "--reason", "essai")[1]
