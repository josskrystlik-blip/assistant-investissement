"""Clés d'accès, signatures, approbations et arrêt d'urgence, tous en ajout seul.

La base ne sait pas vérifier une signature : le module `approval` le fait, et peut le refaire à tout
moment sur les réponses conservées. Elle garantit le reste : usage unique, objet exact, délais,
clé non révoquée, verdict favorable et absence d'arrêt d'urgence.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = {
    "enrolment": """
        id          UUID PRIMARY KEY,
        code_digest TEXT NOT NULL UNIQUE CHECK (code_digest ~ '^[0-9a-f]{64}$'),
        created_at  TIMESTAMPTZ NOT NULL,
        expires_at  TIMESTAMPTZ NOT NULL CHECK (expires_at > created_at)
    """,
    "challenge": """
        id         UUID PRIMARY KEY,
        purpose    TEXT NOT NULL CHECK (purpose IN
            ('REGISTER', 'ADD_KEY', 'LOGIN', 'APPROVE', 'CONFIRM_PROFILE', 'RESUME')),
        target     TEXT NOT NULL,
        subject    JSONB NOT NULL,
        nonce      TEXT NOT NULL UNIQUE CHECK (nonce ~ '^[0-9a-f]{64}$'),
        created_at TIMESTAMPTZ NOT NULL,
        expires_at TIMESTAMPTZ NOT NULL CHECK (expires_at > created_at)
    """,
    "credential": """
        id            UUID PRIMARY KEY,
        credential_id BYTEA NOT NULL UNIQUE,
        public_key    BYTEA NOT NULL,
        label         TEXT NOT NULL CHECK (label <> ''),
        sign_count    BIGINT NOT NULL CHECK (sign_count >= 0),
        created_at    TIMESTAMPTZ NOT NULL,
        enrolment_id  UUID NOT NULL UNIQUE REFERENCES enrolment,
        challenge_id  UUID NOT NULL UNIQUE REFERENCES challenge,
        authorised_by UUID UNIQUE
    """,
    "credential_revocation": """
        key_id     UUID PRIMARY KEY REFERENCES credential,
        reason     TEXT NOT NULL CHECK (reason <> ''),
        revoked_at TIMESTAMPTZ NOT NULL
    """,
    "signature": """
        challenge_id UUID PRIMARY KEY REFERENCES challenge,
        key_id       UUID NOT NULL REFERENCES credential,
        response     TEXT NOT NULL,
        sign_count   BIGINT NOT NULL CHECK (sign_count >= 0),
        signed_at    TIMESTAMPTZ NOT NULL
    """,
    "approval": """
        proposal_id     UUID PRIMARY KEY REFERENCES proposal,
        proposal_digest TEXT NOT NULL,
        profile_version INTEGER NOT NULL REFERENCES risk_profile,
        signature_id    UUID NOT NULL UNIQUE REFERENCES signature,
        approved_at     TIMESTAMPTZ NOT NULL
    """,
    "halt_event": """
        id           INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        halted       BOOLEAN NOT NULL,
        reason       TEXT NOT NULL CHECK (reason <> ''),
        actor        TEXT NOT NULL CHECK (actor <> ''),
        occurred_at  TIMESTAMPTZ NOT NULL,
        signature_id UUID UNIQUE REFERENCES signature,
        CHECK (halted = (signature_id IS NULL))
    """,
}

CHECKS = {
    "signature": """
        IF NOT EXISTS (
            SELECT 1 FROM public.challenge c
             WHERE c.id = NEW.challenge_id AND c.purpose <> 'REGISTER'
               AND NEW.signed_at >= c.created_at AND NEW.signed_at < c.expires_at
        ) THEN
            RAISE EXCEPTION 'signature : défi inconnu ou périmé';
        END IF;
        IF EXISTS (SELECT 1 FROM public.credential_revocation r WHERE r.key_id = NEW.key_id) THEN
            RAISE EXCEPTION 'signature : clé révoquée';
        END IF;
    """,
    "credential": """
        IF NOT EXISTS (
            SELECT 1 FROM public.enrolment e
              JOIN public.challenge c ON c.target = e.id::text AND c.purpose = 'REGISTER'
             WHERE e.id = NEW.enrolment_id AND c.id = NEW.challenge_id
               AND NEW.created_at >= c.created_at
               AND NEW.created_at < c.expires_at AND NEW.created_at < e.expires_at
        ) THEN
            RAISE EXCEPTION 'credential : invitation absente ou périmée';
        END IF;
        IF EXISTS (
            SELECT 1 FROM public.credential k
             WHERE NOT EXISTS (SELECT 1 FROM public.credential_revocation r WHERE r.key_id = k.id)
        ) AND NOT EXISTS (
            SELECT 1 FROM public.signature s JOIN public.challenge c ON c.id = s.challenge_id
             WHERE s.challenge_id = NEW.authorised_by
               AND c.purpose = 'ADD_KEY' AND c.target = NEW.enrolment_id::text
        ) THEN
            RAISE EXCEPTION 'credential : une clé existante doit autoriser cet ajout';
        END IF;
    """,
    "approval": """
        IF NOT EXISTS (
            SELECT 1 FROM public.proposal p
              JOIN public.risk_profile r ON r.version = NEW.profile_version
              JOIN public.signature s ON s.challenge_id = NEW.signature_id
              JOIN public.challenge c ON c.id = s.challenge_id
             WHERE p.id = NEW.proposal_id AND p.digest = NEW.proposal_digest
               AND c.purpose = 'APPROVE' AND c.target = p.id::text
               AND c.subject = jsonb_build_object(
                   'proposal', p.digest, 'profile_version', r.version)
        ) THEN
            RAISE EXCEPTION 'approval : aucune signature pour cette proposition exacte';
        END IF;
        IF NEW.profile_version <> (SELECT max(r.version) FROM public.risk_profile r)
           OR (SELECT v.accepted AND v.profile_version = NEW.profile_version
                 FROM public.risk_verdict v WHERE v.proposal_id = NEW.proposal_id
                ORDER BY v.evaluated_at DESC LIMIT 1) IS NOT TRUE
        THEN
            RAISE EXCEPTION 'approval : aucun verdict favorable avec le profil actuel';
        END IF;
    """,
    "risk_profile": """
        IF NEW.status = 'CONFIRMED' AND NOT EXISTS (
            SELECT 1 FROM public.signature s JOIN public.challenge c ON c.id = s.challenge_id
             WHERE s.challenge_id = NEW.signature_id AND c.purpose = 'CONFIRM_PROFILE'
               AND c.subject -> 'limits' = NEW.limits
        ) THEN
            RAISE EXCEPTION 'risk_profile : confirmation sans signature de ces limites';
        END IF;
    """,
    "halt_event": """
        IF NOT NEW.halted AND NOT EXISTS (
            SELECT 1 FROM public.signature s JOIN public.challenge c ON c.id = s.challenge_id
             WHERE s.challenge_id = NEW.signature_id AND c.purpose = 'RESUME'
               AND c.target = (SELECT h.id::text FROM public.halt_event h
                                WHERE h.id = (SELECT max(l.id) FROM public.halt_event l)
                                  AND h.halted)
        ) THEN
            RAISE EXCEPTION 'halt_event : reprise sans signature de cet arrêt';
        END IF;
    """,
}

PROPOSAL_EVENT = """
    CREATE OR REPLACE FUNCTION proposal_event_check() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        last_sequence INTEGER;
        last_state TEXT;
        step TEXT;
    BEGIN
        SELECT e.sequence, e.state INTO last_sequence, last_state
          FROM public.proposal_event e WHERE e.proposal_id = NEW.proposal_id
         ORDER BY e.sequence DESC LIMIT 1;
        step := coalesce(last_state, '') || '>' || NEW.state;
        IF NEW.sequence <> coalesce(last_sequence, 0) + 1 OR step <> ALL (ARRAY[
            '>DRAFT',
            'DRAFT>PENDING_APPROVAL', 'DRAFT>REJECTED', 'DRAFT>CANCELLED',
            'PENDING_APPROVAL>APPROVED', 'PENDING_APPROVAL>REJECTED',
            'PENDING_APPROVAL>EXPIRED', 'PENDING_APPROVAL>CANCELLED',
            'APPROVED>EXECUTED', 'APPROVED>EXPIRED', 'APPROVED>CANCELLED', 'APPROVED>FAILED'
        ]) THEN
            RAISE EXCEPTION 'proposal_event : transition interdite';
        END IF;
        IF NEW.state IN ('EXECUTED', 'FAILED') THEN
            -- Sera remplacé avec l'exécution simulée, qui exigera une approbation revérifiée.
            RAISE EXCEPTION 'proposal_event : aucune exécution possible pour le moment';
        END IF;
        IF NEW.state IN ('PENDING_APPROVAL', 'APPROVED') AND (
            SELECT h.halted FROM public.halt_event h ORDER BY h.id DESC LIMIT 1
        ) THEN
            RAISE EXCEPTION 'proposal_event : arrêt d''urgence actif';
        END IF;
        IF NEW.state = 'APPROVED' AND NOT EXISTS (
            SELECT 1 FROM public.approval a JOIN public.proposal p ON p.id = a.proposal_id
             WHERE a.proposal_id = NEW.proposal_id AND NEW.occurred_at < p.valid_until
        ) THEN
            RAISE EXCEPTION 'proposal_event : aucune approbation signée et encore valable';
        END IF;
        IF NEW.state IN ('PENDING_APPROVAL', 'APPROVED') AND NOT EXISTS (
            SELECT 1 FROM public.risk_verdict v
              JOIN public.proposal p ON p.id = v.proposal_id
              JOIN public.risk_profile r ON r.version = v.profile_version
             WHERE v.proposal_id = NEW.proposal_id AND v.accepted
               AND (p.mode = 'PAPER'
                    OR (r.status = 'CONFIRMED' AND r.signature_id IS NOT NULL))
        ) THEN
            RAISE EXCEPTION 'proposal_event : aucun verdict de risque favorable';
        END IF;
        IF NEW.state = 'EXPIRED' AND NEW.occurred_at < (
            SELECT p.valid_until FROM public.proposal p WHERE p.id = NEW.proposal_id
        ) THEN
            RAISE EXCEPTION 'proposal_event : proposition encore valable';
        END IF;
        RETURN NEW;
    END $$
"""


def upgrade() -> None:
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
        op.execute(f"""
            CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION append_only()
        """)
    op.execute("ALTER TABLE credential ADD FOREIGN KEY (authorised_by) REFERENCES signature")
    op.execute("ALTER TABLE risk_profile ADD signature_id UUID UNIQUE REFERENCES signature")
    for name, body in CHECKS.items():
        op.execute(f"""
            CREATE FUNCTION {name}_check() RETURNS trigger
            LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
            BEGIN {body} RETURN NEW; END $$
        """)
        op.execute(f"""
            CREATE TRIGGER {name}_signed BEFORE INSERT ON {name}
            FOR EACH ROW EXECUTE FUNCTION {name}_check()
        """)
    op.execute(PROPOSAL_EVENT)
    names = ", ".join(TABLES)
    # Les contrôles ci-dessus lisent ces tables avec les droits de celui qui écrit.
    op.execute(f"GRANT SELECT ON {names} TO ta_read, ta_propose, ta_approve, ta_worker")
    # Inviter ou révoquer une clé reste réservé au propriétaire de la base, ta_admin.
    op.execute("GRANT INSERT ON challenge, credential, signature, approval TO ta_approve")
    # Tout le monde peut arrêter ; reprendre demande une signature.
    op.execute("GRANT INSERT ON halt_event TO ta_propose, ta_approve, ta_worker")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
