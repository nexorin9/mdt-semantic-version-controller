"""Version Chain Data Models for MDT Semantic Version Controller"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class OpinionVersion:
    """意见版本数据类

    表示MDT会诊中某个字段的一条意见版本记录。
    """
    version_id: str                      # 版本ID，格式：field_prefix + 序号，如 radiology_v1.0.0
    field: str                            # 字段名，如 radiology、pathology、surgery
    author_dept: str # 提交科室，如影像科、病理科、外科
    timestamp: datetime # 版本提交时间（含权威时间源）
    opinion_text: str                    # 意见文本内容
    parent_version_id: Optional[str]     # 父版本ID（若有），用于构建DAG
    priority_weight: float               # 优先级权重（由优先级规则引擎计算）
    referenced_by: list[str] = field(default_factory=list)  # 引用此版本的决策ID列表

    def __post_init__(self):
        """数据验证"""
        if not self.version_id:
            raise ValueError("version_id 不能为空")
        if not self.field:
            raise ValueError("field 不能为空")
        if not self.author_dept:
            raise ValueError("author_dept 不能为空")
        if not isinstance(self.timestamp, datetime):
            raise TypeError("timestamp 须为 datetime 对象")

    def add_reference(self, decision_id: str) -> None:
        """登记某决策引用了此版本"""
        if decision_id not in self.referenced_by:
            self.referenced_by.append(decision_id)

    def is_referenced(self) -> bool:
        """是否被任何决策引用"""
        return len(self.referenced_by) > 0

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "version_id": self.version_id,
            "field": self.field,
            "author_dept": self.author_dept,
            "timestamp": self.timestamp.isoformat(),
            "opinion_text": self.opinion_text,
            "parent_version_id": self.parent_version_id,
            "priority_weight": self.priority_weight,
            "referenced_by": self.referenced_by,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OpinionVersion":
        """从字典反序列化"""
        data = data.copy()
        data["timestamp"] = datetime.fromisoformat(data["timestamp"])
        return cls(**data)


@dataclass
class DAGNode:
    """DAG节点数据类

    表示版本DAG图中的一个节点。
    """
    node_id: str                    # 节点ID，与 version_id 相同
    version_id: str                 # 对应的版本ID
    children: list[str] = field(default_factory=list)   # 子版本ID列表
    parents: list[str] = field(default_factory=list)    # 父版本ID列表
    is_dangling: bool = False       # 是否为悬空版本（被引用后又有新版本）

    def add_child(self, child_version_id: str) -> None:
        """添加子版本"""
        if child_version_id not in self.children:
            self.children.append(child_version_id)

    def add_parent(self, parent_version_id: str) -> None:
        """添加父版本"""
        if parent_version_id not in self.parents:
            self.parents.append(parent_version_id)

    def is_leaf(self) -> bool:
        """是否为叶子节点（无子版本）"""
        return len(self.children) == 0

    def is_root(self) -> bool:
        """是否为根节点（无父版本）"""
        return len(self.parents) == 0

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "node_id": self.node_id,
            "version_id": self.version_id,
            "children": self.children,
            "parents": self.parents,
            "is_dangling": self.is_dangling,
        }


@dataclass
class MDTSession:
    """MDT会诊会话数据类

    表示一次完整的多学科会诊会话。
    """
    session_id: str                                    # 会话ID
    versions: dict[str, list[OpinionVersion]] = field(default_factory=dict)  # field -> 版本列表

    def add_version(self, version: OpinionVersion) -> None:
        """添加意见版本"""
        field = version.field
        if field not in self.versions:
            self.versions[field] = []
        self.versions[field].append(version)

    def get_versions(self, field: str) -> list[OpinionVersion]:
        """获取某字段的所有版本"""
        return self.versions.get(field, [])

    def get_latest_version(self, field: str) -> Optional[OpinionVersion]:
        """获取某字段的最新版本"""
        versions = self.get_versions(field)
        if not versions:
            return None
        return max(versions, key=lambda v: v.timestamp)

    def get_all_versions(self) -> list[OpinionVersion]:
        """获取所有版本"""
        all_versions = []
        for field_versions in self.versions.values():
            all_versions.extend(field_versions)
        return all_versions

    def fields(self) -> list[str]:
        """获取所有字段名"""
        return list(self.versions.keys())

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "session_id": self.session_id,
            "versions": {
                field: [v.to_dict() for v in vers]
                for field, vers in self.versions.items()
            },
        }


@dataclass
class ReferencedDecision:
    """被引用的决策数据类

    表示某临床决策引用了某个意见版本。
    """
    dept: str                # 决策科室
    decision: str            # 决策内容
    ref_version_id: str # 被引用的版本ID
    ref_timestamp: datetime # 引用时间

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "dept": self.dept,
            "decision": self.decision,
            "ref_version_id": self.ref_version_id,
            "ref_timestamp": self.ref_timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ReferencedDecision":
        """从字典反序列化"""
        data = data.copy()
        data["ref_timestamp"] = datetime.fromisoformat(data["ref_timestamp"])
        return cls(**data)


# 版本计数器：{field: 序号}
_version_counter: dict[str, int] = {}


def generate_version_id(field: str, major: int = 1, minor: int = 0) -> str:
    """生成版本ID

    格式：field_prefix + v{major}.{minor}.{patch}
    其中 patch 从1开始递增，同一 field 的 patch 每次+1

    Args:
        field: 字段名，如 radiology、pathology、surgery
        major: 主版本号
        minor: 副版本号

    Returns:
        版本ID字符串，如 radiology_v1.0.1

    Example:
        >>> generate_version_id("radiology")
        'radiology_v1.0.1'
        >>> generate_version_id("radiology")
        'radiology_v1.0.2'
    """
    global _version_counter

    # 生成field前缀（将字段名标准化为小写+下划线）
    field_prefix = field.lower().strip().replace(" ", "_")

    # 获取当前计数
    current = _version_counter.get(field_prefix, 0)
    _version_counter[field_prefix] = current + 1

    #格式：field_v{major}.{minor}.{patch}
    return f"{field_prefix}_v{major}.{minor}.{current + 1}"


def reset_version_counter() -> None:
    """重置版本计数器（用于测试）"""
    global _version_counter
    _version_counter.clear()