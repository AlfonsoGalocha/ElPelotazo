"""Importa todos los modelos para que Base.metadata los conozca."""

from backend.app.db.models.core import (  # noqa: F401
    Competition,
    DataSource,
    Player,
    Referee,
    Season,
    Team,
    TeamNameMapping,
)
from backend.app.db.models.calibration_shadow import CalibrationArtifact, CalibrationCut  # noqa: F401
from backend.app.db.models.features import TeamMatchFeatures  # noqa: F401
from backend.app.db.models.publication import FixturePublication, PrematchEvent  # noqa: F401
from backend.app.db.models.capital_lab import (  # noqa: F401
    CapitalLabLedger,
    CapitalLabSettlement,
    CapitalLabTicket,
    CapitalMethodConfig,
)
from backend.app.db.models.standings import StandingsSnapshot  # noqa: F401
from backend.app.db.models.bot_center import (  # noqa: F401
    Bot,
    BotCenterDecision,
    BotConfig,
    BotLedger,
    BotMilestoneReport,
    BotSettlement,
    EvolutionProposal,
    SupervisorReport,
)
from backend.app.db.models.matches import (  # noqa: F401
    Match,
    MatchOdds,
    MatchStatistics,
    PlayerMatchStatistics,
)
from backend.app.db.models.modeling import (  # noqa: F401
    Backtest,
    ModelVersion,
    Prediction,
    PredictionResult,
    SelectorDecisionCandidate,
    SelectorDecisionSnapshot,
)

__all__ = [
    "Competition",
    "Season",
    "Team",
    "TeamNameMapping",
    "Referee",
    "Player",
    "DataSource",
    "Match",
    "MatchStatistics",
    "MatchOdds",
    "PlayerMatchStatistics",
    "TeamMatchFeatures",
    "ModelVersion",
    "Prediction",
    "PredictionResult",
    "Backtest",
    "SelectorDecisionSnapshot",
    "SelectorDecisionCandidate",
    "CapitalMethodConfig",
    "CapitalLabLedger",
    "CapitalLabTicket",
    "CapitalLabSettlement",
    "Bot",
    "BotConfig",
    "BotLedger",
    "BotCenterDecision",
    "BotSettlement",
    "BotMilestoneReport",
    "SupervisorReport",
    "EvolutionProposal",
]
