"""Version Chain Engine for MDT Semantic Version Controller

核心引擎：负责版本的创建、分支、引用登记、版本查询和循环依赖检测。
"""

from datetime import datetime
from typing import Optional

from .models import OpinionVersion, MDTSession, ReferencedDecision, generate_version_id


# 内存存储：session_id -> MDTSession
_sessions: dict[str, MDTSession] = {}

# 引用存储：version_id -> list[ReferencedDecision]
_references: dict[str, list[ReferencedDecision]] = {}


def _get_or_create_session(session_id: str) -> MDTSession:
    """获取或创建会话"""
    if session_id not in _sessions:
        _sessions[session_id] = MDTSession(session_id=session_id)
    return _sessions[session_id]


def create_version(
    session_id: str,
    field: str,
    opinion_text: str,
    author_dept: str,
    timestamp: datetime,
    parent_version_id: Optional[str] = None,
    priority_weight: float = 1.0,
    version_id: Optional[str] = None,
) -> OpinionVersion:
    """创建新版本并写入存储

    Args:
        session_id: 会话ID
        field: 字段名，如 radiology、pathology、surgery
        opinion_text: 意见文本内容
        author_dept: 提交科室
        timestamp: 版本提交时间
        parent_version_id: 父版本ID（若有）
        priority_weight: 优先级权重
        version_id: 指定版本ID（若不提供则自动生成）

    Returns:
        创建的 OpinionVersion 对象

    Raises:
        ValueError: 如果检测到循环依赖
    """
    # 生成版本ID（若未指定）
    if version_id is None:
        version_id = generate_version_id(field)

    # 检测循环依赖（在生成 version_id 之后）
    if parent_version_id:
        if detect_cycle(version_id, parent_version_id):
            raise ValueError(f"检测到循环依赖：{parent_version_id}")

    # 创建版本对象
    version = OpinionVersion(
        version_id=version_id,
        field=field,
        author_dept=author_dept,
        timestamp=timestamp,
        opinion_text=opinion_text,
        parent_version_id=parent_version_id,
        priority_weight=priority_weight,
        referenced_by=[],
    )

    # 获取会话并添加版本
    session = _get_or_create_session(session_id)
    session.add_version(version)

    return version


def branch_version(
    version_id: str,
    new_opinion_text: str,
    author_dept: str,
    timestamp: datetime,
    priority_weight: Optional[float] = None,
) -> OpinionVersion:
    """在现有版本上创建分支（不覆盖原版本）

    Args:
        version_id: 现有版本ID
        new_opinion_text: 新意见文本
        author_dept: 新版本提交科室
        timestamp: 新版本提交时间
        priority_weight: 优先级权重（若不提供则继承原版本）

    Returns:
        创建的新 OpinionVersion 对象

    Raises:
        ValueError: 如果原版本不存在
    """
    # 查找原版本
    original_version = find_version_by_id(version_id)
    if original_version is None:
        raise ValueError(f"原版本不存在：{version_id}")

    # 使用原版本的字段
    field = original_version.field

    # 如果未提供优先级权重，继承原版本
    if priority_weight is None:
        priority_weight = original_version.priority_weight

    # 生成新版本ID
    new_version_id = generate_version_id(field)

    # 创建新版本，以原版本为父版本
    new_version = OpinionVersion(
        version_id=new_version_id,
        field=field,
        author_dept=author_dept,
        timestamp=timestamp,
        opinion_text=new_opinion_text,
        parent_version_id=version_id,
        priority_weight=priority_weight,
        referenced_by=[],
    )

    # 找到原版本所属的会话并添加新版本
    for session in _sessions.values():
        if session.get_latest_version(field):
            # 查找该字段所属的会话
            for sess_field, versions in session.versions.items():
                for v in versions:
                    if v.version_id == version_id:
                        session.add_version(new_version)
                        return new_version

    raise ValueError(f"无法找到版本 {version_id} 所属的会话")


def register_reference(
    version_id: str,
    dept: str,
    decision: str,
    ref_timestamp: datetime,
) -> ReferencedDecision:
    """登记某决策引用了某版本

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
    # 验证版本存在
    version = find_version_by_id(version_id)
    if version is None:
        raise ValueError(f"版本不存在：{version_id}")

    # 创建引用记录
    reference = ReferencedDecision(
        dept=dept,
        decision=decision,
        ref_version_id=version_id,
        ref_timestamp=ref_timestamp,
    )

    # 存储引用
    if version_id not in _references:
        _references[version_id] = []
    _references[version_id].append(reference)

    # 更新版本的引用列表
    version.add_reference(decision)

    return reference


def get_version_chain(session_id: str, field: str) -> list[OpinionVersion]:
    """返回某字段的完整版本链（DAG）

    Args:
        session_id: 会话ID
        field: 字段名

    Returns:
        该字段的所有版本列表（按时间排序）
    """
    if session_id not in _sessions:
        return []

    session = _sessions[session_id]
    versions = session.get_versions(field)

    # 按时间排序
    return sorted(versions, key=lambda v: v.timestamp)


def get_latest_version(session_id: str, field: str) -> Optional[OpinionVersion]:
    """返回某字段的最新版本

    Args:
        session_id: 会话ID
        field: 字段名

    Returns:
        最新版本，若无则返回 None
    """
    if session_id not in _sessions:
        return None

    session = _sessions[session_id]
    return session.get_latest_version(field)


def detect_cycle(version_id: str, parent_version_id: str) -> bool:
    """检测循环依赖，拒绝创建

    通过追溯 parent_version_id 的祖先链，检测是否会形成循环。

    Args:
        version_id: 新版本ID
        parent_version_id: 拟设置的父版本ID

    Returns:
        True 如果会形成循环，False 否则
    """
    if parent_version_id == version_id:
        return True

    # 追溯祖先链
    visited = set()
    current = parent_version_id

    while current:
        if current in visited:
            # 已经访问过，说明有循环
            return True
        visited.add(current)

        # 查找当前版本的父版本
        version = find_version_by_id(current)
        if version is None:
            break
        current = version.parent_version_id

    return False


def find_version_by_id(version_id: str) -> Optional[OpinionVersion]:
    """根据版本ID查找版本

    Args:
        version_id: 版本ID

    Returns:
        找到则返回 OpinionVersion，否则返回 None
    """
    for session in _sessions.values():
        for versions in session.versions.values():
            for version in versions:
                if version.version_id == version_id:
                    return version
    return None


def get_session(session_id: str) -> Optional[MDTSession]:
    """获取会话

    Args:
        session_id: 会话ID

    Returns:
        找到则返回 MDTSession，否则返回 None
    """
    return _sessions.get(session_id)


def get_all_sessions() -> dict[str, MDTSession]:
    """获取所有会话"""
    return _sessions


def get_references(version_id: str) -> list[ReferencedDecision]:
    """获取某版本的所有引用

    Args:
        version_id: 版本ID

    Returns:
        引用列表
    """
    return _references.get(version_id, [])


def clear_storage() -> None:
    """清空所有存储（用于测试）"""
    global _sessions, _references
    _sessions.clear()
    _references.clear()


def load_session(session: MDTSession) -> None:
    """加载会话到存储

    Args:
        session: MDTSession 对象
    """
    _sessions[session.session_id] = session


def sync_from_storage(storage_module) -> None:
    """从 SQLite 存储同步所有会话到内存

    用于 CLI 等场景，每个命令是独立进程，需要从 SQLite 加载已有数据。

    Args:
        storage_module: storage 模块（如 src.version_chain.storage）
    """
    from .models import MDTSession

    global _sessions, _references

    # 获取数据库中所有会话ID
    with storage_module._get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT session_id FROM sessions")
        session_ids = [row[0] for row in cur.fetchall()]

        for session_id in session_ids:
            # 加载该会话的所有版本
            cur.execute(
                "SELECT * FROM versions WHERE session_id = ? ORDER BY field, timestamp ASC",
                (session_id,),
            )
            rows = cur.fetchall()

            if not rows:
                continue

            # 构建 MDTSession
            session = MDTSession(session_id=session_id)
            current_field = None
            current_versions = []

            for row in rows:
                from .storage import _row_to_version
                version = _row_to_version(row)

                if current_field != version.field:
                    if current_versions:
                        session.versions[current_field] = current_versions
                    current_field = version.field
                    current_versions = []

                current_versions.append(version)

                # 加载引用
                cur.execute(
                    "SELECT * FROM version_references WHERE version_id = ?",
                    (version.version_id,),
                )
                ref_rows = cur.fetchall()
                for ref_row in ref_rows:
                    from .storage import _row_to_reference
                    ref = _row_to_reference(ref_row)
                    if version.version_id not in _references:
                        _references[version.version_id] = []
                    _references[version.version_id].append(ref)
                    version.add_reference(f"{ref.dept}:{ref.decision[:20]}")

            if current_versions and current_field:
                session.versions[current_field] = current_versions

            _sessions[session_id] = session