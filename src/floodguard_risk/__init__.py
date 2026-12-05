"""FloodGuard CI - D4 : classification explicable du risque d'inondation (moteur de règles)."""

from .config import Config, ConfigError, load_config
from .engine import NodeState, RiskEngine
from .models import ENGINE_VERSION, Decision, Measurement, RiskLevel, Status

__all__ = [
    "ENGINE_VERSION",
    "Config",
    "ConfigError",
    "Decision",
    "Measurement",
    "NodeState",
    "RiskEngine",
    "RiskLevel",
    "Status",
    "load_config",
]
__version__ = ENGINE_VERSION
