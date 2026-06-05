"""Reference Status Tracker for MDT Semantic Version Controller

追踪每个临床决策引用的意见版本，支持引用链追溯。
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from ..version_chain.engine import (
    find_version_by_id,
    get_all_sessions,
    get_references,
    get_session,
    get_version_chain,
    register_reference,
)
from ..version_chain.models import OpinionVersion, ReferencedDecision


@dataclass
class ReferenceChainNode:
    """引用链节点

    记录引用链中的单个节点。
    """
    version_id: str              # 版本ID
    dept: str                    # 决策科室
    decision: str                # 决策内容
    ref_timestamp: datetime      # 引用时间
    is_active: bool              # 该版本是否仍为活跃版本

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "version_id": self.version_id,
            "dept": self.dept,
            "decision": self.decision,
            "ref_timestamp": self.ref_timestamp.isoformat(),
            "is_active": self.is_active,
        }


@dataclass
class ReferenceChain:
    """完整引用链

    表示某版本的完整引用链（谁、何时、引用了哪个版本）。
    """
    root_version_id: str                       # 起始版本ID
    chain: list[ReferenceChainNode] = None # 引用链节点列表

    def __post_init__(self):
        if self.chain is None:
            self.chain = []

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "root_version_id": self.root_version_id,
            "chain_length": len(self.chain),
            "chain": [node.to_dict() for node in self.chain],
        }


def track_reference(
    version_id: str,
    dept: str,
    decision: str,
    ref_timestamp: datetime,
) -> ReferencedDecision:
    """记录某决策引用了某版本

    这是 register_reference 的别名，提供更语义化的名称。

    Args:
        version_id: 被引用的版本ID
        dept: 决策科室
        decision: 决策内容
        ref_timestamp: 引用时间

    Returns:
        创建的 ReferencedDecision 对象

    Raises:
        ValueError: 如果版本不存在
    """
    return register_reference(version_id, dept, decision, ref_timestamp)


def get_references(version_id: str) -> list[ReferencedDecision]:
    """返回引用某版本的所有决策

    这是对 engine.get_references 的简单封装。

    Args:
        version_id: 版本ID

    Returns:
        引用列表
    """
    from ..version_chain.engine import get_references as engine_get_references
    return engine_get_references(version_id)


def get_reference_chain(version_id: str) -> ReferenceChain:
    """返回某版本的完整引用链（谁、何时、引用了哪个版本）

    追溯某版本被哪些决策引用，以及这些决策的版本是否仍为活跃版本。

    Args:
        version_id: 起始版本ID

    Returns:
        ReferenceChain 对象
    """
    version = find_version_by_id(version_id)
    if version is None:
        return ReferenceChain(root_version_id=version_id)

    # 获取直接引用
    references = get_references(version_id)

    chain_nodes: list[ReferenceChainNode] = []
    for ref in references:
        is_active = is_version_still_active(ref.ref_version_id)
        node = ReferenceChainNode(
            version_id=ref.ref_version_id,
            dept=ref.dept,
            decision=ref.decision,
            ref_timestamp=ref.ref_timestamp,
            is_active=is_active,
        )
        chain_nodes.append(node)

    return ReferenceChain(root_version_id=version_id, chain=chain_nodes)


def is_version_still_active(version_id: str) -> bool:
    """判断某版本是否仍被活跃引用（未被悬空）

    活跃引用的条件：
    1. 版本被至少一个决策引用
    2. 不存在以该版本为父版本的子版本

    Args:
        version_id: 版本ID

    Returns:
        True 如果版本仍被活跃引用，False 如果已悬空
    """
    version = find_version_by_id(version_id)
    if version is None:
        return False

    # 检查是否被引用
    if not version.is_referenced():
        return False

    # 检查是否存在子版本（说明该版本已被替代，不再活跃）
    for session in get_all_sessions().values():
        for field_versions in session.versions.values():
            for v in field_versions:
                if v.parent_version_id == version_id and v.field == version.field:
                    #存在子版本，说明该版本已被替代
                    return False

    return True


def get_active_referrers(session_id: str) -> list[dict]:
    """返回某会话中所有活跃引用者

    遍历某会话所有版本，找出仍在活跃引用的版本及其引用者。

    Args:
        session_id: 会话ID

    Returns:
        活跃引用者列表，每项包含 version_id、dept、decision、ref_timestamp
    """
    session = get_session(session_id)
    if session is None:
        return []

    active_referrers: list[dict] = []

    for field in session.fields():
        versions = get_version_chain(session_id, field)
        for version in versions:
            if not version.is_referenced():
                continue

            if not is_version_still_active(version.version_id):
                continue

            # 版本被引用且仍活跃
            references = get_references(version.version_id)
            for ref in references:
                active_referrers.append({
                    "version_id": version.version_id,
                    "field": field,
                    "dept": ref.dept,
                    "decision": ref.decision,
                    "ref_timestamp": ref.ref_timestamp.isoformat(),
                })

    return active_referrers