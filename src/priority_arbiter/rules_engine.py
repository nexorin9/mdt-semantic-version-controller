"""Priority Rule Engine for MDT Semantic Version Controller

配置化优先级规则引擎，支持影像科vs病理科vs外科的不同权重配置。
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class OverrideCondition:
    """Override条件配置

    表示在特定条件下触发的权重增量。
    """
    condition_type: str  # 条件类型，如 "intraoperative", "frozen_pathology", "emergency"
    weight_delta: float  # 权重增量
    description: str # 条件描述


@dataclass
class PriorityRule:
    """优先级规则数据类

    表示某个科室的优先级配置规则。
    """
    dept: str                           # 科室名称，如影像科、病理科、外科
    base_weight: float # 基础权重
    override_conditions: list[OverrideCondition] = field(default_factory=list)  # Override条件列表
    exceptions: list[str] = field(default_factory=list)  # 例外场景列表

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            "dept": self.dept,
            "base_weight": self.base_weight,
            "override_conditions": [
                {
                    "condition_type": oc.condition_type,
                    "weight_delta": oc.weight_delta,
                    "description": oc.description,
                }
                for oc in self.override_conditions
            ],
            "exceptions": self.exceptions,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PriorityRule":
        """从字典反序列化"""
        override_conditions = [
            OverrideCondition(
                condition_type=oc["condition_type"],
                weight_delta=oc["weight_delta"],
                description=oc.get("description", ""),
            )
            for oc in data.get("override_conditions", [])
        ]
        return cls(
            dept=data["dept"],
            base_weight=data["base_weight"],
            override_conditions=override_conditions,
            exceptions=data.get("exceptions", []),
        )


# 内存中存储的规则
_rules_store: dict[str, PriorityRule] = {}


def load_rules(config_path: str) -> dict[str, PriorityRule]:
    """从YAML加载优先级规则

    Args:
        config_path: YAML配置文件路径

    Returns:
        科室名 -> PriorityRule 的字典
    """
    import yaml
    from pathlib import Path

    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    priority_rules_config = config.get("priority_rules", {})
    rules = {}

    for dept, rule_data in priority_rules_config.items():
        base_weight = rule_data.get("base_weight", 50.0)
        override_conditions = []
        for oc in rule_data.get("override_conditions", []):
            override_conditions.append(OverrideCondition(
                condition_type=oc["condition_type"],
                weight_delta=oc["weight_delta"],
                description=oc.get("description", ""),
            ))
        exceptions = rule_data.get("exceptions", [])

        rules[dept] = PriorityRule(
            dept=dept,
            base_weight=base_weight,
            override_conditions=override_conditions,
            exceptions=exceptions,
        )

    global _rules_store
    _rules_store = rules
    return rules


def get_rules() -> dict[str, PriorityRule]:
    """获取当前加载的规则"""
    return _rules_store.copy()


def compute_priority(dept: str, event_type: str, context: Optional[dict] = None) -> float:
    """计算某科室在某场景下的优先级权重

    Args:
        dept: 科室名称
        event_type: 事件类型，如 "frozen_pathology", "imaging_review", "surgery"
        context: 额外上下文信息（如术中冰冻标志、时钟偏移标志等）

    Returns:
        计算后的优先级权重
    """
    if dept not in _rules_store:
        return 50.0  # 默认权重

    rule = _rules_store[dept]
    base = rule.base_weight

    # 检查override条件
    override_delta = get_override_weight(dept, event_type)

    # 检查例外
    exception_delta = get_exception_weight(dept, context or {})

    return base + override_delta + exception_delta


def get_dept_weight(dept: str) -> float:
    """获取科室基础权重

    Args:
        dept: 科室名称

    Returns:
        基础权重，若科室不存在返回50.0
    """
    if dept not in _rules_store:
        return 50.0
    return _rules_store[dept].base_weight


def get_override_weight(dept: str, event_type: str) -> float:
    """获取override条件带来的权重增量

    Args:
        dept: 科室名称
        event_type: 事件类型

    Returns:
        权重增量，若无匹配返回0.0
    """
    if dept not in _rules_store:
        return 0.0

    rule = _rules_store[dept]
    for oc in rule.override_conditions:
        if oc.condition_type == event_type:
            return oc.weight_delta

    return 0.0


def get_exception_weight(dept: str, context: dict) -> float:
    """获取例外的权重调整

    Args:
        dept: 科室名称
        context: 上下文信息，包含例外标志

    Returns:
        权重调整值，若无匹配返回0.0
    """
    if dept not in _rules_store:
        return 0.0

    rule = _rules_store[dept]
    exception_adjustment = 0.0

    for exc in rule.exceptions:
        # 例外标记在context中的键名
        exc_key = exc.lower().replace(" ", "_")
        if context.get(exc_key, False):
            exception_adjustment -= 10.0  # 例外情况降低权重

    return exception_adjustment


def clear_rules() -> None:
    """清除已加载的规则（用于测试）"""
    global _rules_store
    _rules_store.clear()