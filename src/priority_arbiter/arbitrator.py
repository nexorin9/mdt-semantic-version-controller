"""Priority Arbitration Advisor for MDT Semantic Version Controller

当多科室意见冲突时，生成优先级仲裁建议。
"""

from dataclasses import dataclass, field
from typing import Optional

from ..version_chain.models import OpinionVersion
from ..version_chain.indexer import query_by_field
from .rules_engine import get_rules, compute_priority


@dataclass
class ArbitrationResult:
    """仲裁结果数据类"""
    winning_version: OpinionVersion
    losing_versions: list[OpinionVersion]
    reasons: list[str]
    session_id: str
    field: str

    def to_dict(self) -> dict:
        return {
            "winning_version": self.winning_version.to_dict(),
            "losing_versions": [v.to_dict() for v in self.losing_versions],
            "reasons": self.reasons,
            "session_id": self.session_id,
            "field": self.field,
        }


@dataclass
class ConflictExplanation:
    """优先级冲突解释数据类"""
    version_a_id: str
    version_b_id: str
    dept_a: str
    dept_b: str
    weight_a: float
    weight_b: float
    explanation: str
    suggested_winner: str  # version_id

    def to_dict(self) -> dict:
        return {
            "version_a_id": self.version_a_id,
            "version_b_id": self.version_b_id,
            "dept_a": self.dept_a,
            "dept_b": self.dept_b,
            "weight_a": self.weight_a,
            "weight_b": self.weight_b,
            "explanation": self.explanation,
            "suggested_winner": self.suggested_winner,
        }


class Arbitrator:
    """优先级仲裁器

    当多科室对同一字段提交不同版本意见时，基于优先级规则引擎生成仲裁建议。
    """

    def __init__(self, rules: Optional[dict] = None):
        """初始化仲裁器

        Args:
            rules: 优先级规则字典，若为None则使用全局规则
        """
        self.rules = rules if rules is not None else get_rules()

    def arbitrate(self, session_id: str, field: str) -> ArbitrationResult:
        """对某字段的多版本意见生成仲裁建议

        Args:
            session_id: 会话ID
            field: 字段名

        Returns:
            ArbitrationResult，包含胜出版本、落选版本和原因列表
        """
        versions = query_by_field(session_id, field)
        if not versions:
            raise ValueError(f"会话 {session_id} 字段 {field} 无版本记录")

        ranked = self.rank_versions(versions, self.rules)

        winning = ranked[0]
        losing = ranked[1:]

        reasons = self._generate_reasons(winning, losing)

        return ArbitrationResult(
            winning_version=winning,
            losing_versions=losing,
            reasons=reasons,
            session_id=session_id,
            field=field,
        )

    def rank_versions(
        self,
        versions: list[OpinionVersion],
        rules: dict,
    ) -> list[OpinionVersion]:
        """按优先级权重对版本排序

        排序规则（依次）：
        1. 优先级权重高的优先
        2. 权重相同时，时间早的优先（更早的决策更权威）
        3. 再相同则版本ID字典序

        Args:
            versions: 版本列表
            rules: 优先级规则

        Returns:
           排序后的版本列表（权重高→低）
        """
        def sort_key(v: OpinionVersion) -> tuple:
            weight = v.priority_weight
            #负号实现降序
            return (-weight, v.timestamp, v.version_id)

        return sorted(versions, key=sort_key)

    def generate_arbitration_report(
        self,
        winning_version: OpinionVersion,
        losing_versions: list[OpinionVersion],
        reasons: list[str],
    ) -> dict:
        """生成仲裁报告

        Args:
            winning_version: 胜出版本
            losing_versions: 落选版本列表
            reasons: 仲裁原因列表

        Returns:
            仲裁报告字典
        """
        return {
            "winning_version": {
                "version_id": winning_version.version_id,
                "field": winning_version.field,
                "author_dept": winning_version.author_dept,
                "priority_weight": winning_version.priority_weight,
                "opinion_text": winning_version.opinion_text,
                "timestamp": winning_version.timestamp.isoformat(),
            },
            "losing_versions": [
                {
                    "version_id": v.version_id,
                    "field": v.field,
                    "author_dept": v.author_dept,
                    "priority_weight": v.priority_weight,
                    "opinion_text": v.opinion_text,
                    "timestamp": v.timestamp.isoformat(),
                }
                for v in losing_versions
            ],
            "arbitration_reasons": reasons,
        }

    def suggest_final_opinion(
        self,
        session_id: str,
        field: str,
        event_type: Optional[str] = None,
    ) -> dict:
        """生成最终意见建议（供医务部参考）

        Args:
            session_id: 会话ID
            field: 字段名
            event_type: 事件类型（如 "frozen_pathology"），用于计算动态权重

        Returns:
            建议字典，包含建议内容和依据
        """
        result = self.arbitrate(session_id, field)
        winning = result.winning_version

        # 计算各科室基础权重供参考
        dept_weights = {}
        for v in result.losing_versions + [winning]:
            if v.author_dept not in dept_weights:
                dept_weights[v.author_dept] = get_dept_weight(v.author_dept)

        return {
            "suggested_version_id": winning.version_id,
            "suggested_opinion": winning.opinion_text,
            "suggested_dept": winning.author_dept,
            "suggested_weight": winning.priority_weight,
            "suggestion_basis": (
                f"基于优先级规则，{winning.author_dept}（权重{winning.priority_weight}）"
                f"的意见优先于其他科室，建议以此版本作为最终意见。"
            ),
            "dept_base_weights": dept_weights,
            "event_type": event_type or "default",
        }

    def explain_priority_conflict(
        self,
        version_a: OpinionVersion,
        version_b: OpinionVersion,
    ) -> ConflictExplanation:
        """解释两个版本优先级冲突的原因

        Args:
            version_a: 版本A
            version_b: 版本B

        Returns:
            ConflictExplanation，包含冲突原因和建议胜者
        """
        weight_a = version_a.priority_weight
        weight_b = version_b.priority_weight

        if weight_a > weight_b:
            winner_id = version_a.version_id
            explanation = (
                f"{version_a.author_dept}（权重{weight_a}）优先于 "
                f"{version_b.author_dept}（权重{weight_b}），差距{weight_a - weight_b:.1f}。"
            )
        elif weight_b > weight_a:
            winner_id = version_b.version_id
            explanation = (
                f"{version_b.author_dept}（权重{weight_b}）优先于 "
                f"{version_a.author_dept}（权重{weight_a}），差距{weight_b - weight_a:.1f}。"
            )
        else:
            # 权重相同时，时间早优先
            if version_a.timestamp <= version_b.timestamp:
                winner_id = version_a.version_id
                explanation = (
                    f"权重相同（均为{weight_a}），但{version_a.author_dept}提交时间更早（"
                    f"{version_a.timestamp.isoformat()}），因此优先。"
                )
            else:
                winner_id = version_b.version_id
                explanation = (
                    f"权重相同（均为{weight_b}），但{version_b.author_dept}提交时间更早（"
                    f"{version_b.timestamp.isoformat()}），因此优先。"
                )

        return ConflictExplanation(
            version_a_id=version_a.version_id,
            version_b_id=version_b.version_id,
            dept_a=version_a.author_dept,
            dept_b=version_b.author_dept,
            weight_a=weight_a,
            weight_b=weight_b,
            explanation=explanation,
            suggested_winner=winner_id,
        )

    def _generate_reasons(
        self,
        winning: OpinionVersion,
        losing: list[OpinionVersion],
    ) -> list[str]:
        """生成仲裁原因列表"""
        reasons = []

        reasons.append(
            f"{winning.author_dept}提交的版本（{winning.version_id}）"
            f"优先级权重最高（{winning.priority_weight}）。"
        )

        for v in losing:
            delta = winning.priority_weight - v.priority_weight
            reasons.append(
                f"{v.author_dept}版本（{v.version_id}）权重{v.priority_weight}，"
                f"与胜者差距{delta:.1f}。"
            )

        # 检查是否有术中场景
        if winning.field in ("pathology", "radiology"):
            reasons.append(
                f"该字段（{winning.field}）在{winning.author_dept}权重体系中具有较高基础权重，"
                f"建议优先参考。"
            )

        return reasons


def arbitrate(session_id: str, field: str) -> ArbitrationResult:
    """便捷函数：对某字段的多版本意见生成仲裁建议"""
    arbitrator = Arbitrator()
    return arbitrator.arbitrate(session_id, field)


def suggest_final_opinion(
    session_id: str,
    field: str,
    event_type: Optional[str] = None,
) -> dict:
    """便捷函数：生成最终意见建议"""
    arbitrator = Arbitrator()
    return arbitrator.suggest_final_opinion(session_id, field, event_type)


def explain_conflict(
    version_a: OpinionVersion,
    version_b: OpinionVersion,
) -> ConflictExplanation:
    """便捷函数：解释两个版本优先级冲突的原因"""
    arbitrator = Arbitrator()
    return arbitrator.explain_priority_conflict(version_a, version_b)