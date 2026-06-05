"""Dangling Reference Detector for MDT Semantic Version Controller

当某版本被引用后原科室又提交新版本，检测器输出悬空引用告警。
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from ..version_chain.engine import (
    find_version_by_id,
    get_all_sessions,
    get_references,
    get_session,
    get_version_chain,
)
from ..version_chain.models import OpinionVersion, ReferencedDecision


# 术中场景关键词（用于判断是否为术中冰冻/影像复核场景）
_INTRAOPERATIVE_KEYWORDS = [
    "术中",
    "冰冻",
    "术中冰冻",
    "术中影像",
    "开腹",
    "术中复核",
    "术中诊断",
]


@dataclass
class DanglingEvent:
    """悬空引用事件

    记录一次悬空引用的详细信息。
    """
    old_version: OpinionVersion           # 被引用的旧版本
    new_version: OpinionVersion           # 替代旧版本的新版本
    referencing_decision: ReferencedDecision  # 引用了旧版本的决策
    time_delta_seconds: float             # 新旧版本时间差（秒）
    is_intraoperative: bool               # 是否为术中场景
    session_id: str                       # 会话ID
    field: str                            # 字段名

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "old_version_id": self.old_version.version_id,
            "new_version_id": self.new_version.version_id,
            "field": self.field,
            "session_id": self.session_id,
            "time_delta_seconds": self.time_delta_seconds,
            "is_intraoperative": self.is_intraoperative,
            "referencing_decision": {
                "dept": self.referencing_decision.dept,
                "decision": self.referencing_decision.decision,
                "ref_version_id": self.referencing_decision.ref_version_id,
                "ref_timestamp": self.referencing_decision.ref_timestamp.isoformat(),
            },
            "old_version_timestamp": self.old_version.timestamp.isoformat(),
            "new_version_timestamp": self.new_version.timestamp.isoformat(),
            "old_version_author": self.old_version.author_dept,
            "new_version_author": self.new_version.author_dept,
        }


def detect_dangling_reference(version_id: str) -> bool:
    """检测某版本是否已被引用但被新版本替代

    悬空条件：
    1. 版本被某决策引用
    2. 存在后续版本（子版本）

    Args:
        version_id: 版本ID

    Returns:
        True 如果版本为悬空引用，False 否则
    """
    version = find_version_by_id(version_id)
    if version is None:
        return False

    # 检查是否被引用
    if not version.is_referenced():
        return False

    # 检查是否存在子版本（新版本替代了它）
    # 通过查找所有会话中同一字段且 parent_version_id 指向此版本的版本
    for session in get_all_sessions().values():
        for field_versions in session.versions.values():
            for v in field_versions:
                if v.parent_version_id == version_id and v.field == version.field:
                    return True

    return False


def get_dangling_events(session_id: str) -> list[DanglingEvent]:
    """返回某会话所有悬空事件

    遍历某会话所有版本，找出所有悬空引用事件。

    Args:
        session_id: 会话ID

    Returns:
        DanglingEvent 列表
    """
    session = get_session(session_id)
    if session is None:
        return []

    events: list[DanglingEvent] = []
    is_intraop = is_intraoperative_scenario(session_id)

    for field in session.fields():
        versions = get_version_chain(session_id, field)
        if len(versions) < 2:
            continue

        # 按时间排序
        sorted_versions = sorted(versions, key=lambda v: v.timestamp)

        for i in range(1, len(sorted_versions)):
            child_version = sorted_versions[i]
            parent_version_id = child_version.parent_version_id
            if parent_version_id is None:
                continue

            parent_version = find_version_by_id(parent_version_id)
            if parent_version is None:
                continue

            # 悬空条件：父版本被引用，且有子版本（说明父版本被替代）
            if not parent_version.is_referenced():
                continue

            # 获取引用父版本的决策
            references = get_references(parent_version_id)
            if not references:
                continue

            # 父版本被引用，且有子版本存在（悬空）
            for ref in references:
                time_delta = compute_time_delta(parent_version, child_version)
                event = DanglingEvent(
                    old_version=parent_version,
                    new_version=child_version,
                    referencing_decision=ref,
                    time_delta_seconds=time_delta,
                    is_intraoperative=is_intraop,
                    session_id=session_id,
                    field=field,
                )
                events.append(event)

    return events


def compute_time_delta(old_version: OpinionVersion, new_version: OpinionVersion) -> float:
    """计算新旧版本时间差（秒）

    Args:
        old_version: 旧版本
        new_version: 新版本

    Returns:
        时间差（秒）
    """
    delta = new_version.timestamp - old_version.timestamp
    return abs(delta.total_seconds())


def is_intraoperative_scenario(session_id: str) -> bool:
    """判断是否为术中冰冻/影像复核场景（用于优先级调整）

    通过检查会话中是否有相关字段（如 radiology）且版本时间间隔较短
    来判断是否为术中场景。

    Args:
        session_id: 会话ID

    Returns:
        True 如果可能为术中场景，False 否则
    """
    session = get_session(session_id)
    if session is None:
        return False

    # 检查是否包含 radiology 字段（影像科常用于术中复核）
    if "radiology" not in session.fields():
        return False

    versions = get_version_chain(session_id, "radiology")
    if len(versions) < 2:
        return False

    # 检查版本时间间隔：术中场景通常版本间隔较短（< 30 分钟）
    # 且引用了旧版本后又快速提交新版本
    for i in range(1, len(versions)):
        delta = compute_time_delta(versions[i - 1], versions[i])
        if delta < 30 * 60:  # 30 分钟内
            # 检查旧版本是否被引用
            if versions[i - 1].is_referenced():
                return True

    return False


def generate_dangling_report(dangling_events: list[DanglingEvent]) -> dict:
    """生成悬空引用清单

    Args:
        dangling_events: 悬空事件列表

    Returns:
        报告字典
    """
    if not dangling_events:
        return {
            "total_events": 0,
            "events": [],
            "summary": "无悬空引用事件",
        }

    total_intraoperative = sum(1 for e in dangling_events if e.is_intraoperative)
    total_time_delta = sum(e.time_delta_seconds for e in dangling_events)
    avg_time_delta = total_time_delta / len(dangling_events) if dangling_events else 0

    return {
        "total_events": len(dangling_events),
        "intraoperative_events": total_intraoperative,
        "average_time_delta_seconds": avg_time_delta,
        "events": [e.to_dict() for e in dangling_events],
        "summary": f"共检测到 {len(dangling_events)} 个悬空引用事件，其中 {total_intraoperative} 个为术中场景",
    }