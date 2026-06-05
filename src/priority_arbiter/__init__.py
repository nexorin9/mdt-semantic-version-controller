"""Priority Arbiter Module for MDT Semantic Version Controller

配置化优先级规则引擎，支持影像科vs病理科vs外科的不同权重配置。
"""

from .rules_engine import (
    OverrideCondition,
    PriorityRule,
    load_rules,
    get_rules,
    compute_priority,
    get_dept_weight,
    get_override_weight,
    get_exception_weight,
    clear_rules,
)
from .arbitrator import (
    Arbitrator,
    ArbitrationResult,
    ConflictExplanation,
    arbitrate,
    suggest_final_opinion,
    explain_conflict,
)
from .config_loader import (
    ConfigLoader,
    AppConfig,
    DeptMapping,
    AlertThresholds,
    AuthoritativeTimestampPreference,
    ReportFormatConfig,
    get_default_loader,
    reload_config,
)

__all__ = [
    "OverrideCondition",
    "PriorityRule",
    "load_rules",
    "get_rules",
    "compute_priority",
    "get_dept_weight",
    "get_override_weight",
    "get_exception_weight",
    "clear_rules",
    "Arbitrator",
    "ArbitrationResult",
    "ConflictExplanation",
    "arbitrate",
    "suggest_final_opinion",
    "explain_conflict",
    "ConfigLoader",
    "AppConfig",
    "DeptMapping",
    "AlertThresholds",
    "AuthoritativeTimestampPreference",
    "ReportFormatConfig",
    "get_default_loader",
    "reload_config",
]