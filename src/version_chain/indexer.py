"""Version Chain Indexer and Query API for MDT Semantic Version Controller"""

from datetime import datetime
from typing import Optional

from .models import OpinionVersion
from .storage import load_session, load_versions


def query_by_session(session_id: str) -> dict[str, list[OpinionVersion]]:
    """返回某会话所有版本（按字段分组）

    Args:
        session_id: 会话ID

    Returns:
        dict[field -> list[OpinionVersion]]
    """
    return load_session(session_id)


def query_by_field(session_id: str, field: str) -> list[OpinionVersion]:
    """返回某字段版本链（按时间升序）

    Args:
        session_id: 会话ID
        field: 字段名

    Returns:
        list[OpinionVersion]，按 timestamp 升序排列
    """
    return load_versions(session_id, field)


def query_by_dept(session_id: str, dept: str) -> list[OpinionVersion]:
    """返回某科室提交的所有版本

    Args:
        session_id: 会话ID
        dept: 科室名

    Returns:
        list[OpinionVersion]，按 timestamp 升序排列
    """
    session_data = load_session(session_id)
    result: list[OpinionVersion] = []
    for versions in session_data.values():
        for version in versions:
            if version.author_dept == dept:
                result.append(version)
    result.sort(key=lambda v: v.timestamp)
    return result


def query_by_timerange(
    session_id: str,
    start_ts: datetime,
    end_ts: datetime,
) -> list[OpinionVersion]:
    """按时间范围查询版本

    Args:
        session_id: 会话ID
        start_ts: 起始时间（闭区间）
        end_ts: 结束时间（闭区间）

    Returns:
        list[OpinionVersion]，落在 [start_ts, end_ts] 区间内的版本
    """
    session_data = load_session(session_id)
    result: list[OpinionVersion] = []
    for versions in session_data.values():
        for version in versions:
            if start_ts <= version.timestamp <= end_ts:
                result.append(version)
    result.sort(key=lambda v: v.timestamp)
    return result


def query_dangling_versions(session_id: str) -> list[OpinionVersion]:
    """返回某会话中所有悬空版本（被引用后又有新版本的版本）

    悬空版本的判定逻辑：
    - 版本A被某决策引用（referenced_by 非空）
    -同一字段下在A之后又有新版本B提交（B 的 parent_version_id == A 或 B.timestamp > A.timestamp）
    则A为悬空版本。

    Args:
        session_id: 会话ID

    Returns:
        list[OpinionVersion]，所有悬空版本
    """
    session_data = load_session(session_id)
    dangling: list[OpinionVersion] = []

    for field, versions in session_data.items():
        if len(versions) < 2:
            continue

        versions_sorted = sorted(versions, key=lambda v: v.timestamp)

        for i, version in enumerate(versions_sorted):
            if not version.is_referenced():
                continue

            # 查找同字段下时间戳更晚的后代版本
            later_versions = [
                v for v in versions_sorted[i + 1 :]
                if v.parent_version_id == version.version_id
                or v.timestamp > version.timestamp
            ]
            if later_versions:
                dangling.append(version)

    return dangling


def count_versions(session_id: str, field: str) -> int:
    """返回某字段版本总数

    Args:
        session_id: 会话ID
        field: 字段名

    Returns:
        版本数量
    """
    versions = load_versions(session_id, field)
    return len(versions)