"""Tests for DAG Builder and Topological Sort"""

import pytest
from datetime import datetime
from typing import Optional

from src.version_chain.models import OpinionVersion, DAGNode
from src.version_chain.dag_builder import (
    build_dag,
    topological_sort,
    find_ancestors,
    find_descendants,
    get_version_path,
    mark_dangling_versions,
)


def create_version(version_id: str, field: str, author_dept: str,
                   parent_version_id: Optional[str] = None,
                   timestamp: Optional[datetime] = None,
                   referenced_by: Optional[list] = None) -> OpinionVersion:
    """Helper to create OpinionVersion for testing"""
    if timestamp is None:
        timestamp = datetime(2024, 1, 1, 10, 0, 0)
    return OpinionVersion(
        version_id=version_id,
        field=field,
        author_dept=author_dept,
        timestamp=timestamp,
        opinion_text=f"Opinion for {version_id}",
        parent_version_id=parent_version_id,
        priority_weight=1.0,
        referenced_by=referenced_by or [],
    )


def test_build_dag_simple_chain():
    """测试简单版本链的DAG构建"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", "v1", datetime(2024, 1, 1, 11, 0)),
        create_version("v3", "radiology", "影像科", "v2", datetime(2024, 1, 1, 12, 0)),
    ]

    dag = build_dag(versions)

    assert len(dag) == 3
    assert "v1" in dag
    assert "v2" in dag
    assert "v3" in dag

    # 检查父子关系
    assert dag["v1"].parents == []
    assert dag["v1"].children == ["v2"]
    assert dag["v2"].parents == ["v1"]
    assert dag["v2"].children == ["v3"]
    assert dag["v3"].parents == ["v2"]
    assert dag["v3"].children == []


def test_build_dag_with_branch():
    """测试带分支的DAG构建"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", "v1", datetime(2024, 1, 1, 11, 0)),
        create_version("v2b", "radiology", "病理科", "v1", datetime(2024, 1, 1, 11, 30)),
    ]

    dag = build_dag(versions)

    assert len(dag) == 3
    # v1 是根节点
    assert dag["v1"].is_root()
    assert set(dag["v1"].children) == {"v2", "v2b"}
    # v2 和 v2b 是兄弟节点
    assert dag["v2"].parents == ["v1"]
    assert dag["v2b"].parents == ["v1"]


def test_build_dag_dangling_detection():
    """测试悬空版本检测"""
    versions = [
        create_version("v1", "radiology", "影像科", None,
                       datetime(2024, 1, 1, 10, 0), ["decision_1"]),
        create_version("v2", "radiology", "影像科", "v1",
                       datetime(2024, 1, 1, 11, 0)),
    ]

    dag = build_dag(versions)

    # v1 被引用后又有 v2，所以 v1 是悬空的
    assert dag["v1"].is_dangling
    assert not dag["v2"].is_dangling


def test_topological_sort():
    """测试拓扑排序"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", "v1", datetime(2024, 1, 1, 11, 0)),
        create_version("v3", "radiology", "影像科", "v2", datetime(2024, 1, 1, 12, 0)),
    ]

    dag = build_dag(versions)
    sorted_ids = topological_sort(dag)

    # 验证排序结果
    assert sorted_ids == ["v1", "v2", "v3"]


def test_topological_sort_complex():
    """测试复杂DAG的拓扑排序"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", "v1", datetime(2024, 1, 1, 10, 30)),
        create_version("v3", "radiology", "影像科", "v1", datetime(2024, 1, 1, 11, 0)),
        create_version("v4", "radiology", "影像科", "v2", datetime(2024, 1, 1, 12, 0)),
        create_version("v5", "radiology", "影像科", "v3", datetime(2024, 1, 1, 12, 30)),
    ]

    dag = build_dag(versions)
    sorted_ids = topological_sort(dag)

    # v1 必须在 v2, v3 之前
    assert sorted_ids.index("v1") < sorted_ids.index("v2")
    assert sorted_ids.index("v1") < sorted_ids.index("v3")
    # v2, v3 必须在 v4, v5 之前
    assert sorted_ids.index("v2") < sorted_ids.index("v4")
    assert sorted_ids.index("v3") < sorted_ids.index("v5")


def test_find_ancestors():
    """测试查找祖先版本"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", "v1", datetime(2024, 1, 1, 11, 0)),
        create_version("v3", "radiology", "影像科", "v2", datetime(2024, 1, 1, 12, 0)),
    ]

    dag = build_dag(versions)
    ancestors = find_ancestors("v3", dag)

    assert "v1" in ancestors
    assert "v2" in ancestors
    assert "v3" not in ancestors


def test_find_descendants():
    """测试查找后代版本"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", "v1", datetime(2024, 1, 1, 11, 0)),
        create_version("v3", "radiology", "影像科", "v2", datetime(2024, 1, 1, 12, 0)),
    ]

    dag = build_dag(versions)
    descendants = find_descendants("v1", dag)

    assert "v2" in descendants
    assert "v3" in descendants
    assert "v1" not in descendants


def test_get_version_path():
    """测试查找两个版本之间的路径"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", "v1", datetime(2024, 1, 1, 11, 0)),
        create_version("v3", "radiology", "影像科", "v2", datetime(2024, 1, 1, 12, 0)),
    ]

    dag = build_dag(versions)
    path = get_version_path("v1", "v3", dag)

    assert path == ["v1", "v2", "v3"]


def test_get_version_path_no_path():
    """测试无法到达的两个版本"""
    versions = [
        create_version("v1", "radiology", "影像科", None, datetime(2024, 1, 1, 10, 0)),
        create_version("v2", "radiology", "影像科", None, datetime(2024, 1, 1, 11, 0)),  # 无父子关系
        create_version("v3", "radiology", "影像科", "v2", datetime(2024, 1, 1, 12, 0)),
    ]

    dag = build_dag(versions)
    path = get_version_path("v1", "v3", dag)

    assert path is None


def test_mark_dangling_versions():
    """测试悬空版本标记"""
    versions = [
        create_version("v1", "radiology", "影像科", None,
                       datetime(2024, 1, 1, 10, 0), ["decision_1"]),
        create_version("v2", "radiology", "影像科", "v1",
                       datetime(2024, 1, 1, 11, 0)),
    ]

    dag = build_dag(versions)
    dag = mark_dangling_versions(dag)

    assert dag["v1"].is_dangling
    assert not dag["v2"].is_dangling