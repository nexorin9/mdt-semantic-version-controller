"""Audit Reporter Implementation for MDT Semantic Version Controller

生成：
- 版本链完整报告（JSON）
- 冲突事件报告（JSON，含悬空引用与责任归因）
- HTML格式报告（可打印）
- 合规举证包（JSON+HTML+审计日志）
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..version_chain.engine import get_session
from ..version_chain.models import OpinionVersion, MDTSession
from ..conflict_detector.detector import get_dangling_events, generate_dangling_report
from ..conflict_detector.notifier import build_alert_message, generate_attribution_factors, build_recommended_actions
from ..priority_arbiter.arbitrator import Arbitrator

# Jinja2 environment for HTML template rendering
_TEMPLATE_DIR = Path(__file__).parent / "templates"
_JINJA_ENV = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


class AuditReporter:
    """审计报告生成器

    为 MDT 会诊会话生成符合卫健委电子病历基本规范的可追溯审计报告。
    """

    def __init__(self, session_id: str):
        """初始化审计报告生成器

        Args:
            session_id: MDT 会诊会话 ID
        """
        self.session_id = session_id
        self.session = get_session(session_id)
        self.generated_at = datetime.now()

    # ------------------------------------------------------------------
    # 版本链报告
    # ------------------------------------------------------------------

    def generate_version_chain_report(self) -> dict:
        """生成版本链完整报告（JSON）

        Returns:
            包含所有字段版本链的 JSON 报告
        """
        if self.session is None:
            return {
                "session_id": self.session_id,
                "error": "会话不存在",
                "generated_at": self.generated_at.isoformat(),
            }

        fields_report = {}
        for field in self.session.fields():
            versions = self.session.get_versions(field)
            sorted_versions = sorted(versions, key=lambda v: v.timestamp)

            field_chain = []
            for v in sorted_versions:
                node = {
                    "version_id": v.version_id,
                    "field": v.field,
                    "author_dept": v.author_dept,
                    "timestamp": v.timestamp.isoformat(),
                    "opinion_text": v.opinion_text,
                    "parent_version_id": v.parent_version_id,
                    "priority_weight": v.priority_weight,
                    "referenced_by": v.referenced_by,
                }
                field_chain.append(node)

            fields_report[field] = {
                "total_versions": len(field_chain),
                "chain": field_chain,
            }

        return {
            "session_id": self.session_id,
            "report_type": "version_chain",
            "generated_at": self.generated_at.isoformat(),
            "total_fields": len(fields_report),
            "fields": fields_report,
        }

    # ------------------------------------------------------------------
    # 冲突报告
    # ------------------------------------------------------------------

    def generate_conflict_report(self) -> dict:
        """生成冲突事件报告（JSON）

        包含悬空引用、责任归因和医务部建议操作。

        Returns:
            冲突事件 JSON 报告
        """
        if self.session is None:
            return {
                "session_id": self.session_id,
                "error": "会话不存在",
                "generated_at": self.generated_at.isoformat(),
            }

        dangling_events = get_dangling_events(self.session_id)
        dangling_report = generate_dangling_report(dangling_events)

        # 为每个悬空事件生成归因因素和建议操作
        enriched_events = []
        total_intraoperative = dangling_report.get("intraoperative_events", 0)
        for event in dangling_events:
            alert_msg = build_alert_message(event)
            attribution = generate_attribution_factors(event)
            recommended = build_recommended_actions(event)

            enriched_events.append({
                "event": event.to_dict(),
                "alert_message": alert_msg,
                "attribution_factors": attribution,
                "recommended_actions": recommended,
            })

        return {
            "session_id": self.session_id,
            "report_type": "conflict",
            "generated_at": self.generated_at.isoformat(),
            "total_dangling_events": len(dangling_events),
            "dangling_summary": {
                "total_events": dangling_report.get("total_events", 0),
                "intraoperative_events": total_intraoperative,
                "average_time_delta_seconds": dangling_report.get("average_time_delta_seconds", 0.0),
            },
            "events": enriched_events,
        }

    # ------------------------------------------------------------------
    # HTML 报告（由 render_report 统一使用 Jinja2 模板渲染）
    # ------------------------------------------------------------------

    def generate_html_report(self) -> str:
        """生成 HTML 格式报告（可打印，内部调用 Jinja2 模板）

        Returns:
            HTML 字符串
        """
        return self.render_report()

    # ------------------------------------------------------------------
    # 合规举证包
    # ------------------------------------------------------------------

    def generate_compliance_package(self) -> dict:
        """生成合规举证包

        包含：JSON版本链报告 + JSON冲突报告 + HTML报告 + 审计日志摘要。

        Returns:
            合规举证包字典
        """
        version_report = self.generate_version_chain_report()
        conflict_report = self.generate_conflict_report()
        html_report = self.generate_html_report()

        # 构造合规包
        package = {
            "package_id": f"CP-{self.session_id}-{int(self.generated_at.timestamp())}",
            "session_id": self.session_id,
            "generated_at": self.generated_at.isoformat(),
            "report_type": "compliance_package",
            "version_chain_report": version_report,
            "conflict_report": conflict_report,
            "html_report_length": len(html_report),
            "audit_log": {
                "reporter": "AuditReporter",
                "reporter_version": "1.0.0",
                "session_id": self.session_id,
                "generated_at": self.generated_at.isoformat(),
                "compliance_standard": "卫健委电子病历基本规范（2010版）",
            },
        }

        return package

    # ------------------------------------------------------------------
    # 导出方法
    # ------------------------------------------------------------------

    def export_to_json(self, output_path: str) -> str:
        """导出合规举证包为 JSON 文件

        Args:
            output_path: 输出文件路径

        Returns:
            写入的文件路径
        """
        package = self.generate_compliance_package()
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(package, f, ensure_ascii=False, indent=2)
        return output_path

    def export_to_html(self, output_path: str) -> str:
        """导出 HTML 报告为文件

        Args:
            output_path: 输出文件路径

        Returns:
            写入的文件路径
        """
        html = self.generate_html_report()
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
        return output_path

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    def _html_error_page(self, message: str) -> str:
        """生成错误页面 HTML"""
        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="UTF-8"><title>报告生成失败</title></head>
<body>
    <h1>报告生成失败</h1>
    <p>{message}</p>
</body>
</html>"""

    # ------------------------------------------------------------------
    # Jinja2 模板渲染
    # ------------------------------------------------------------------

    def _enrich_version_chain(self) -> dict:
        """为版本链补充 is_dangling / is_latest 标记，供模板使用"""
        version_chain = self.generate_version_chain_report()
        fields = version_chain.get("fields", {})

        for field_name, field_data in fields.items():
            chain = field_data["chain"]
            # 建立 version_id → index 映射
            vid_to_idx = {v["version_id"]: i for i, v in enumerate(chain)}
            # 找出所有悬空版本（有子版本的被引用旧版本）
            dangling_ids = set()
            for v in chain:
                if v["parent_version_id"] and v["parent_version_id"] in vid_to_idx:
                    parent_idx = vid_to_idx[v["parent_version_id"]]
                    if parent_idx < len(chain) - 1:
                        dangling_ids.add(v["parent_version_id"])

            for v in chain:
                v["is_dangling"] = v["version_id"] in dangling_ids
                v["is_latest"] = (v == chain[-1])

        return version_chain

    def render_report(
        self,
        arbitration_results: Optional[list] = None,
        hospital_name: str = "某三级医院",
        report_title: str = "MDT多学科会诊 — 语义版本审计报告",
        report_subtitle: str = "多学科会诊意见语义版本控制与冲突检测报告",
    ) -> str:
        """使用 Jinja2 模板渲染 HTML 报告

        Args:
            arbitration_results: 仲裁建议列表（可选）
            hospital_name: 医院名称
            report_title: 报告标题
            report_subtitle: 报告副标题

        Returns:
            HTML 字符串
        """
        if self.session is None:
            return self._html_error_page("会话不存在")

        version_chain = self._enrich_version_chain()
        conflict_report = self.generate_conflict_report()

        template = _JINJA_ENV.get_template("report_template.html")

        html = template.render(
            title=f"MDT会诊语义版本审计报告 — {self.session_id}",
            hospital_name=hospital_name,
            report_title=report_title,
            report_subtitle=report_subtitle,
            session_id=self.session_id,
            generated_at=self.generated_at.strftime("%Y-%m-%d %H:%M:%S"),
            report_version="1.0.0",
            compliance_standard="卫健委电子病历基本规范（2010版）",
            system_version="mdt-semantic-version-controller v1.0.0",
            version_chain=version_chain,
            conflict_report=conflict_report,
            arbitration_results=arbitration_results or [],
        )
        return html

    def generate_html_report(self) -> str:
        """生成 HTML 格式报告（可打印，内部调用模板渲染）

        Returns:
            HTML 字符串
        """
        return self.render_report()
