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
from backend.app.db.models.features import TeamMatchFeatures  # noqa: F401
from backend.app.db.models.publication import FixturePublication  # noqa: F401
from backend.app.db.models.capital_lab import (  # noqa: F401
    CapitalLabLedger,
    CapitalLabSettlement,
    CapitalLabTicket,
    CapitalMethodConfig,
)
from backend.app.db.models.standings import StandingsSnapshot  # noqa: F401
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
]
