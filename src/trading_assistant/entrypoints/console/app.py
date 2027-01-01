"""Console locale d'approbation.

Une session donne à lire, refuser, annuler et arrêter. Approuver, confirmer ses limites et reprendre
exigent chaque fois une nouvelle signature. Rien ici ne transmet d'ordre à Trade Republic.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException

from trading_assistant.analysis.adapters.postgres import PostgresAnalysisStore
from trading_assistant.approval.application.service import ApprovalService
from trading_assistant.approval.domain.signing import Purpose
from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.domain.proposal import ProposalRecord
from trading_assistant.decision.domain.state import State
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.console.guard import Guard
from trading_assistant.entrypoints.console.session import ABSOLUTE, Sessions
from trading_assistant.execution.application.service import Declaration, ExecutionService
from trading_assistant.execution.domain.reconciliation import FollowUp
from trading_assistant.risk.adapters.postgres import PostgresRiskProfileStore
from trading_assistant.risk.domain.operation import CURRENCY, Mode
from trading_assistant.shared.clock import Clock, as_utc, iso_utc
from trading_assistant.shared.errors import AppError, ExecutionError, InvalidValueError
from trading_assistant.shared.money import Money, Quantity

ACTOR = "utilisateur-console"
COOKIE = "ta_session"
_HERE = Path(__file__).parent
_RECENT = 20


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Short = Annotated[str, Field(max_length=200)]
Answer = Annotated[str, Field(max_length=32_768)]


class SignatureRequest(_Body):
    purpose: Short
    target: Short = ""
    seen: Short = ""


class Signed(_Body):
    challenge: Short
    response: Answer


class Code(_Body):
    code: Short


class NewKeyRequest(Signed):
    code: Short
    label: Short


class Closing(_Body):
    id: Short
    reason: Short


class Target(_Body):
    id: Short


class DeclarationRequest(_Body):
    id: Short
    quantity: Short
    price: Short
    costs: Short
    executed_at: Short


class LinkRequest(_Body):
    id: Short
    references: Annotated[list[Short], Field(min_length=1, max_length=50)]


class Reason(_Body):
    reason: Short


class Nothing(_Body):
    pass


class NoSessionError(Exception):
    pass


def _decimal(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",")


def _exact(text: str) -> str:
    """Accepte la virgule française."""
    return text.strip().replace(",", ".")


def _declaration(body: DeclarationRequest) -> Declaration:
    try:
        executed_at = as_utc(datetime.fromisoformat(body.executed_at))
    except ValueError:
        raise InvalidValueError("date ou heure invalide") from None
    return Declaration(
        Quantity.of(_exact(body.quantity)),
        Quantity.of(_exact(body.price)).value,
        Money.of(_exact(body.costs), CURRENCY),
        executed_at,
    )


def _cents(money: Money) -> str:
    return f"{Money.rounded(money.amount, money.currency).amount:.2f}".replace(".", ",")


def _templates() -> Environment:
    environment = Environment(
        loader=FileSystemLoader(_HERE / "templates"), autoescape=True, undefined=StrictUndefined
    )
    environment.filters["iso"] = iso_utc
    environment.filters["decimal"] = _decimal
    environment.filters["cents"] = _cents
    return environment


def _follow_up(service: ExecutionService, record: ProposalRecord) -> FollowUp | None:
    """Suivi d'un ordre réel déjà approuvé."""
    for portfolio in service.portfolios():
        if portfolio.id == record.proposal.portfolio_id:
            items = service.follow_up(portfolio.name).items
            return next((i for i in items if i.expected.proposal.id == record.proposal.id), None)
    return None


def create_app(engine: Engine, clock: Clock, port: int) -> FastAPI:  # noqa: PLR0915
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Guard, origin=wiring.console_origin(port))
    app.mount("/static", StaticFiles(directory=_HERE / "static"), name="static")
    sessions = Sessions(clock)
    templates = _templates()
    logger = structlog.get_logger()

    @contextmanager
    def service() -> Iterator[tuple[Connection, ApprovalService]]:
        """Une transaction par demande : tout est enregistré avec son audit, ou rien."""
        with engine.begin() as connection:
            yield connection, wiring.approvals(connection, clock, ACTOR, port)

    def executions(connection: Connection) -> ExecutionService:
        return wiring.executions(connection, clock, ACTOR, port)

    def simulate(proposal_id: str) -> None:
        with engine.begin() as connection:
            executions(connection).simulate(proposal_id)

    def refresh() -> None:
        """Clôt ce qui est périmé et rapproche ce qui est certain, avant tout affichage."""
        with engine.begin() as connection:
            wiring.decisions(connection, clock, ACTOR).expire()
        with engine.begin() as connection:
            for portfolio in executions(connection).portfolios():
                executions(connection).reconcile(portfolio.name)

    def render(page: str, **values: object) -> HTMLResponse:
        return HTMLResponse(templates.get_template(page).render(**values))

    def session(request: Request) -> str:
        """Exige une session dont la clé est toujours active."""
        token = request.cookies.get(COOKIE, "")
        key_id = sessions.key_id(token)
        with service() as (_, approvals):
            if key_id is None or key_id not in {key.id for key in approvals.active_keys()}:
                sessions.close(token)
                raise NoSessionError
        return token

    logged_in = Annotated[str, Depends(session)]

    # Erreurs : une phrase claire, jamais de détail interne.

    def refuse(request: Request, status: int, message: str) -> Response:
        if request.method == "POST":
            return JSONResponse({"error": message}, status)
        page = render("error.html", message=message)
        page.status_code = status
        return page

    @app.exception_handler(NoSessionError)
    def no_session(request: Request, _error: Exception) -> Response:
        if request.method == "POST":
            return JSONResponse({"error": "session fermée : se reconnecter"}, 401)
        return RedirectResponse("/login", 303)

    @app.exception_handler(AppError)
    def refused(request: Request, error: AppError) -> Response:
        logger.warning("console : refus", code=error.code, path=request.url.path)
        return refuse(request, 409, str(error))

    @app.exception_handler(RequestValidationError)
    def malformed(request: Request, _error: Exception) -> Response:
        return refuse(request, 422, "demande mal formée")

    @app.exception_handler(HTTPException)
    def http_error(request: Request, error: HTTPException) -> Response:
        return refuse(request, error.status_code, "page introuvable")

    @app.exception_handler(DBAPIError)
    def database(request: Request, error: DBAPIError) -> Response:
        kind = type(error.orig).__name__
        logger.error("console : base", code="DATABASE", detail=kind)
        return refuse(request, 500, "la base a refusé : rien n'est enregistré")

    # Pages

    @app.get("/login")
    def login_page() -> HTMLResponse:
        return render("login.html")

    @app.get("/enroll")
    def enroll_page() -> HTMLResponse:
        return render("enroll.html")

    @app.get("/")
    def home(_session: logged_in) -> HTMLResponse:
        refresh()
        with service() as (connection, approvals):
            store = PostgresProposalStore(connection)
            records = store.recent(_RECENT)[::-1]
            waiting = [r for r in store.open() if r.state is State.PENDING_APPROVAL]
            halt = approvals.halt_state()
            return render(
                "home.html",
                waiting=waiting,
                recent=[r for r in records if r.state is not State.PENDING_APPROVAL],
                names=store.instrument_names(),
                keys=approvals.active_keys(),
                profile=PostgresRiskProfileStore(connection).current(),
                halt=halt,
                halt_seen=approvals.fingerprint(Purpose.RESUME, str(halt.id)) if halt else "",
            )

    @app.get("/proposals/{proposal_id}")
    def proposal_page(proposal_id: str, _session: logged_in) -> HTMLResponse:
        refresh()
        with service() as (connection, approvals):
            store = PostgresProposalStore(connection)
            record = store.get(proposal_id)
            review = None
            if record.state is State.PENDING_APPROVAL:
                review = wiring.decisions(connection, clock, ACTOR).review(proposal_id)
            follow_up = _follow_up(executions(connection), record)
            sheet = None
            if follow_up and record.state is State.APPROVED and not approvals.halt_state():
                sheet = executions(connection).order_sheet(proposal_id)
            return render(
                "proposal.html",
                record=record,
                order=record.proposal.operation,
                review=review,
                seen=approvals.fingerprint(Purpose.APPROVE, proposal_id),
                name=store.instrument_names()[record.proposal.operation.symbol],
                halt=approvals.halt_state(),
                follow_up=follow_up,
                sheet=sheet,
                execution=executions(connection).execution(proposal_id),
            )

    @app.get("/analyses/{analysis_id}")
    def analysis_page(analysis_id: str, _session: logged_in) -> HTMLResponse:
        with engine.begin() as connection:
            found = PostgresAnalysisStore(connection).get(analysis_id)
            names = PostgresProposalStore(connection).instrument_names()
            return render("analysis.html", analysis=found, name=names.get(found.symbol or ""))

    @app.get("/follow-up")
    def follow_up_page(_session: logged_in) -> HTMLResponse:
        refresh()
        with engine.begin() as connection:
            found = []
            for portfolio in executions(connection).portfolios():
                paper, problem = None, ""
                try:
                    paper = wiring.reporting(connection, clock, paper=True).valuation(
                        portfolio.name
                    )
                except ExecutionError as error:
                    problem = str(error)
                found.append(
                    {
                        "name": portfolio.name,
                        "report": executions(connection).follow_up(portfolio.name),
                        "simulated": wiring.executions_store(connection).simulated(portfolio.id),
                        "paper": paper,
                        "problem": problem,
                    }
                )
            names = PostgresProposalStore(connection).instrument_names()
            return render("follow_up.html", portfolios=found, names=names)

    @app.get("/profile")
    def profile_page(_session: logged_in) -> HTMLResponse:
        with service() as (connection, approvals):
            profile = wiring.risk_profiles(connection, clock, ACTOR).current()
            can_confirm = profile.status == "PLACEHOLDER" and not profile.limits.missing
            seen = ""
            if can_confirm:
                seen = approvals.fingerprint(Purpose.CONFIRM_PROFILE, str(profile.version))
            return render("profile.html", profile=profile, can_confirm=can_confirm, seen=seen)

    # Signatures

    def started(found: tuple[str, str]) -> JSONResponse:
        return JSONResponse({"challenge": found[0], "options": found[1]})

    @app.post("/api/login/start")
    def login_start(_body: Nothing) -> JSONResponse:
        with service() as (_, approvals):
            return started(approvals.start_signature(Purpose.LOGIN, ""))

    @app.post("/api/login")
    def login(body: Signed) -> JSONResponse:
        with service() as (_, approvals):
            key_id = approvals.login(body.challenge, body.response)
        answer = JSONResponse({"next": "/"})
        answer.set_cookie(
            COOKIE,
            sessions.open(key_id),
            max_age=int(ABSOLUTE.total_seconds()),
            httponly=True,
            samesite="strict",
        )
        return answer

    @app.post("/api/logout")
    def logout(_body: Nothing, token: logged_in) -> JSONResponse:
        sessions.close(token)
        answer = JSONResponse({"next": "/login"})
        answer.delete_cookie(COOKIE, httponly=True, samesite="strict")
        return answer

    @app.post("/api/keys/authorise/start")
    def authorise_start(body: Code) -> JSONResponse:
        """Rend un défi pour une clé existante, ou rien si aucune clé n'existe encore."""
        with service() as (_, approvals):
            if not approvals.active_keys():
                return JSONResponse({})
            return started(approvals.start_signature(Purpose.ADD_KEY, body.code))

    @app.post("/api/keys/authorise")
    def authorise(body: Signed) -> JSONResponse:
        with service() as (_, approvals):
            approvals.authorise_key(body.challenge, body.response)
        return JSONResponse({})

    @app.post("/api/keys/start")
    def key_start(body: Code) -> JSONResponse:
        with service() as (_, approvals):
            return started(approvals.start_registration(body.code))

    @app.post("/api/keys")
    def key_finish(body: NewKeyRequest) -> JSONResponse:
        with service() as (_, approvals):
            approvals.finish_registration(body.code, body.challenge, body.label, body.response)
        return JSONResponse({"next": "/login"})

    @app.post("/api/signatures/start")
    def signature_start(body: SignatureRequest, _session: logged_in) -> JSONResponse:
        if body.purpose not in signed_actions:
            raise HTTPException(404)
        with service() as (_, approvals):
            return started(approvals.start_signature(Purpose(body.purpose), body.target, body.seen))

    signed_actions: dict[str, Callable[[ApprovalService, str, str], object]] = {
        "APPROVE": ApprovalService.approve,
        "CONFIRM_PROFILE": ApprovalService.confirm_profile,
        "RESUME": ApprovalService.resume,
    }

    @app.post("/api/signatures/{purpose}")
    def signature_finish(purpose: str, body: Signed, _session: logged_in) -> JSONResponse:
        if purpose not in signed_actions:
            raise HTTPException(404)
        with service() as (_, approvals):
            done = signed_actions[purpose](approvals, body.challenge, body.response)
        if isinstance(done, ProposalRecord) and done.proposal.operation.mode is Mode.PAPER:
            try:
                simulate(done.proposal.id)
            except AppError as error:  # l'approbation reste ; la page propose de réessayer
                logger.warning("console : simulation différée", code=error.code)
        return JSONResponse({})

    # Suites d'une approbation : elles décrivent un résultat et ne donnent aucun pouvoir

    @app.post("/api/executions/simulate")
    def simulate_again(body: Target, _session: logged_in) -> JSONResponse:
        simulate(body.id)
        return JSONResponse({})

    @app.post("/api/executions/declare")
    def declare(body: DeclarationRequest, _session: logged_in) -> JSONResponse:
        with engine.begin() as connection:
            executions(connection).declare(body.id, _declaration(body))
        return JSONResponse({})

    @app.post("/api/executions/link")
    def link(body: LinkRequest, _session: logged_in) -> JSONResponse:
        with engine.begin() as connection:
            executions(connection).link(body.id, body.references)
        return JSONResponse({})

    @app.post("/api/executions/close")
    def close(body: Closing, _session: logged_in) -> JSONResponse:
        with engine.begin() as connection:
            executions(connection).close(body.id, body.reason)
        return JSONResponse({})

    # Actions qui ne font que fermer : la session suffit

    @app.post("/api/proposals/reject")
    def reject(body: Closing, _session: logged_in) -> JSONResponse:
        with engine.begin() as connection:
            wiring.decisions(connection, clock, ACTOR).reject(body.id, body.reason)
        return JSONResponse({})

    @app.post("/api/proposals/cancel")
    def cancel(body: Closing, _session: logged_in) -> JSONResponse:
        with engine.begin() as connection:
            wiring.decisions(connection, clock, ACTOR).cancel(body.id, body.reason)
        return JSONResponse({})

    @app.post("/api/halt")
    def halt(body: Reason, _session: logged_in) -> JSONResponse:
        with service() as (_, approvals):
            approvals.halt(body.reason)
        return JSONResponse({})

    return app
