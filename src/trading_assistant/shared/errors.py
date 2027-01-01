"""Erreurs métier : un code stable par cas, traduit une seule fois par point d'entrée."""

from typing import ClassVar


class AppError(Exception):
    """Erreur attendue, sans donnée sensible dans son message."""

    code: ClassVar[str] = "APP_ERROR"


class InvalidValueError(AppError):
    code = "INVALID_VALUE"


class CurrencyMismatchError(AppError):
    code = "CURRENCY_MISMATCH"


class AuditIntegrityError(AppError):
    code = "AUDIT_INTEGRITY"


class ImportRefusedError(AppError):
    """Le fichier entier est refusé. Le message cite une ligne ou une colonne, jamais un contenu."""

    code = "IMPORT_REFUSED"


class LedgerError(AppError):
    code = "LEDGER_INCONSISTENT"


class PortfolioError(AppError):
    code = "PORTFOLIO_REQUEST"


class MarketDataError(AppError):
    """Échec d'un fournisseur ou demande invalide. Le message ne cite jamais l'adresse appelée."""

    code = "MARKET_DATA"


class QuotaExceededError(MarketDataError):
    code = "MARKET_DATA_QUOTA"


class NewsError(AppError):
    code = "NEWS"


class AnalysisError(AppError):
    code = "ANALYSIS_REQUEST"


class StrategyError(AppError):
    code = "STRATEGY"


class RiskProfileError(AppError):
    code = "RISK_PROFILE"


class ProposalError(AppError):
    code = "PROPOSAL_REQUEST"


class ForbiddenTransitionError(ProposalError):
    code = "PROPOSAL_TRANSITION"


class ApprovalError(AppError):
    """Signature, clé ou session refusée."""

    code = "APPROVAL_REFUSED"


class HaltedError(AppError):
    code = "TRADING_HALTED"


class ExecutionError(AppError):
    code = "EXECUTION_REQUEST"


class AccessError(AppError):
    """Service lancé avec un autre compte SQL que le sien."""

    code = "ACCESS_DENIED"
