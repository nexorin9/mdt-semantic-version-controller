"""Conflict Detector Module for MDT Semantic Version Controller

检测版本悬空引用、追踪引用状态、生成告警消息。
"""

from .detector import (
    DanglingEvent,
    detect_dangling_reference,
    get_dangling_events,
    compute_time_delta,
    is_intraoperative_scenario,
    generate_dangling_report,
)
from .tracker import (
    ReferenceChainNode,
    ReferenceChain,
    track_reference,
    get_references,
    get_reference_chain,
    is_version_still_active,
    get_active_referrers,
)
from .notifier import (
    build_alert_message,
    generate_attribution_factors,
    build_recommended_actions,
    format_alert_json,
)

__all__ = [
    "DanglingEvent",
    "detect_dangling_reference",
    "get_dangling_events",
    "compute_time_delta",
    "is_intraoperative_scenario",
    "generate_dangling_report",
    "ReferenceChainNode",
    "ReferenceChain",
    "track_reference",
    "get_references",
    "get_reference_chain",
    "is_version_still_active",
    "get_active_referrers",
    "build_alert_message",
    "generate_attribution_factors",
    "build_recommended_actions",
    "format_alert_json",
]