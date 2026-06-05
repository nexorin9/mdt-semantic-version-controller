"""卫健委电子病历基本规范（2010版）合规格式化模块

提供符合《电子病历基本规范（试行）》可追溯要求的报告格式化与验证。
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


AUTHORITATIVE_SOURCE_PRIORITY = {
    "device": 1, # 设备时钟（最高权威）
    "his": 2,         # HIS系统时钟
    "manual": 3,     # 人工补录
    "unknown": 4,    # 未知来源
}


@dataclass
class ComplianceTimestamp:
    """带权威来源标注的时间戳"""
    timestamp: datetime
    source: str  # device / his / manual / unknown
    raw_value: str  # 原始字符串


def format_timestamp_authorized(ts: datetime, source: str) -> str:
    """格式化为符合规范的时间戳（含权威来源标注）

    依据《电子病历基本规范（试行）》对时间戳的权威性要求，
    标注时间来源，设备时钟优先于HIS时钟，HIS优先于人工补录。

    Args:
        ts: datetime 对象
        source: 时间来源，device（设备）/ his / manual / unknown

    Returns:
        符合规范的带标注时间字符串，格式：YYYY-MM-DD HH:mm:ss [来源:xxx]
    """
    if not isinstance(ts, datetime):
        raise TypeError("ts 须为 datetime 对象")

    normalized_source = source.lower().strip()
    if normalized_source not in {"device", "his", "manual", "unknown"}:
        normalized_source = "unknown"

    formatted = ts.strftime("%Y-%m-%d %H:%M:%S")
    source_label = normalized_source.upper()
    if normalized_source == "device":
        source_label = "设备时钟"
    elif normalized_source == "his":
        source_label = "HIS时钟"
    elif normalized_source == "manual":
        source_label = "人工补录"
    else:
        source_label = "未知来源"

    return f"{formatted} [来源:{source_label}]"


def parse_compliance_timestamp(ts_str: str) -> ComplianceTimestamp:
    """从合规格式时间字符串解析出 datetime 和 source

    Args:
        ts_str: format_timestamp_authorized 输出的字符串

    Returns:
        ComplianceTimestamp 对象
    """
    import re
    match = re.match(r"(.+?)\s*\[来源:(.+?)\]", ts_str)
    if match:
        raw_ts = match.group(1).strip()
        source = match.group(2).strip().lower()
    else:
        raw_ts = ts_str.strip()
        source = "unknown"

    dt = datetime.fromisoformat(raw_ts)
    return ComplianceTimestamp(timestamp=dt, source=source, raw_value=raw_ts)


def format_version_chain_section(versions: list) -> dict:
    """版本链部分符合卫健委规范格式

    依据《电子病历基本规范（试行）》第十二条、第十六条关于
    电子病历修改痕迹可追溯的要求格式化版本链。

    Args:
        versions: OpinionVersion 列表（建议已按 timestamp 排序）

    Returns:
        符合规范格式的版本链字典
    """
    formatted_versions = []
    for i, v in enumerate(versions):
        # 构建版本序号（符合电子病历基本规范的可追溯编号）
        seq_num = i + 1
        is_first = (seq_num == 1)
        is_latest = (v == versions[-1])

        formatted_versions.append({
            "序号": seq_num,
            "版本ID": v.version_id,
            "字段名": v.field,
            "提交科室": v.author_dept,
            "时间戳": format_timestamp_authorized(v.timestamp, "his"),
            "意见内容": v.opinion_text,
            "父版本ID": v.parent_version_id or "—",
            "优先级权重": round(v.priority_weight, 2),
            "引用状态": "已被引用" if v.is_referenced() else "未被引用",
            "引用者列表": v.referenced_by if v.referenced_by else [],
            "版本属性": {
                "首版": is_first,
                "最新版本": is_latest,
                "修订轮次": seq_num,
            },
        })

    return {
        "版本链": {
            "总版本数": len(formatted_versions),
            "版本列表": formatted_versions,
        }
    }


def format_conflict_section(dangling_events: list) -> dict:
    """冲突事件部分符合卫健委规范格式

    依据《电子病历基本规范（试行）》关于医疗质量安全管理与
    电子病历信息安全的条款格式化悬空引用冲突事件。

    Args:
        dangling_events: 悬空引用事件列表

    Returns:
        符合规范格式的冲突事件字典
    """
    formatted_events = []
    for event in dangling_events:
        old_v = event.old_version
        new_v = event.new_version
        delta = event.time_delta_seconds

        formatted_events.append({
            "冲突类型": "悬空引用",
            "旧版本": {
                "版本ID": old_v.version_id,
                "字段": old_v.field,
                "提交科室": old_v.author_dept,
                "时间戳": format_timestamp_authorized(old_v.timestamp, "his"),
                "意见内容": old_v.opinion_text,
            },
            "新版本": {
                "版本ID": new_v.version_id,
                "字段": new_v.field,
                "提交科室": new_v.author_dept,
                "时间戳": format_timestamp_authorized(new_v.timestamp, "his"),
                "意见内容": new_v.opinion_text,
            },
            "时间差（秒）": round(delta, 2),
            "是否术中场景": getattr(event, "is_intraoperative", False),
            "涉及的临床决策": getattr(event, "referencing_decisions", []),
        })

    return {
        "冲突事件": {
            "总事件数": len(formatted_events),
            "事件列表": formatted_events,
        }
    }


def format_attribution_factors(factors: list) -> list:
    """归因因素符合卫健委规范表述

    将内部归因因素列表转换为符合医疗质量安全管理语境的专业表述。

    Args:
        factors: 归因因素字符串列表

    Returns:
        符合规范表述的归因因素列表
    """
    standard_factor_labels = {
        "surgical_reference_window": "外科引用窗口期",
        "clock_skew": "设备时钟偏移",
        "system_alert_mechanism": "系统告警机制缺失",
        "his_latency": "HIS系统延迟",
        "manual_entry_delay": "人工补录延迟",
        "intraoperative_urgent": "术中紧急场景",
        "multi_department_coord": "多科室协同时效",
    }

    formatted = []
    for factor in factors:
        key = factor.lower().strip().replace(" ", "_")
        label = standard_factor_labels.get(key, factor)
        formatted.append({
            "归因因素代码": key,
            "归因因素名称": label,
            "建议处理": _get_factor_recommendation(key),
        })
    return formatted


def _get_factor_recommendation(factor_key: str) -> str:
    """根据归因因素代码返回建议处理措施"""
    recommendations = {
        "surgical_reference_window": "建议医务部评估外科操作时间窗口的合理性",
        "clock_skew": "建议信息科核查设备时钟同步配置",
        "system_alert_mechanism": "建议信息科完善版本变更告警规则",
        "his_latency": "建议信息科排查HIS系统时间戳记录延迟",
        "manual_entry_delay": "建议医务部规范人工补录时效要求",
        "intraoperative_urgent": "建议医务部制定术中紧急场景特殊处理流程",
        "multi_department_coord": "建议医务部优化多科室会诊协同流程",
    }
    return recommendations.get(factor_key, "建议进一步核查原因")


def generate_compliance_header(
    session_id: str,
    hospital_name: str = "某三级医院",
    session_title: str = "MDT多学科会诊",
    participants: Optional[list[str]] = None,
    session_date: Optional[datetime] = None,
) -> dict:
    """生成合规报告头部

    依据《电子病历基本规范（试行）》第八条、第十条关于
    电子病历基本内容和使用授权的要求生成报告头部。

    Args:
        session_id: MDT 会诊会话ID
        hospital_name: 医院名称
        session_title: 会诊标题
        participants: 参与科室/人员列表
        session_date: 会诊日期

    Returns:
        符合规范格式的报告头部字典
    """
    now = session_date or datetime.now()
    return {
        "报告标识": {
            "报告ID": f"CR-{session_id}-{now.strftime('%Y%m%d%H%M%S')}",
            "版本": "1.0",
            "合规标准": "卫健委电子病历基本规范（2010版）",
        },
        "会诊基本信息": {
            "会诊ID": session_id,
            "会诊标题": session_title,
            "医院名称": hospital_name,
            "会诊日期": format_timestamp_authorized(now, "his"),
            "报告生成时间": format_timestamp_authorized(now, "device"),
            "参与科室": participants or [],
        },
        "法规依据": {
            "依据名称": "电子病历基本规范（试行）",
            "发布机关": "卫生部",
            "发布日期": "2010-12-27",
            "相关条款": "第八条、第十条、第十二条、第十六条",
        },
    }


def validate_compliance(report: dict) -> dict:
    """验证报告是否符合卫健委规范

    检查报告中是否包含必需字段、格式是否正确。

    Args:
        report: 合规举证包字典（来自 generate_compliance_package）

    Returns:
        验证结果字典，包含 valid / errors / warnings
    """
    errors = []
    warnings = []

    # 检查顶层必需字段
    required_top = {"session_id", "report_type", "generated_at"}
    for field in required_top:
        if field not in report:
            errors.append(f"缺少必需字段：{field}")

    # 检查报告类型
    if "report_type" in report:
        valid_types = {
            "version_chain", "conflict", "compliance_package",
            "version_chain_compliance", "conflict_compliance"
        }
        if report["report_type"] not in valid_types:
            warnings.append(f"报告类型 '{report['report_type']}' 非标准")

    # 检查时间戳格式（若存在 generated_at）
    if "generated_at" in report:
        try:
            dt = datetime.fromisoformat(report["generated_at"])
            if dt.year< 2000 or dt.year > 2100:
                warnings.append("generated_at 年份异常，可能未正确解析")
        except (ValueError, TypeError):
            errors.append("generated_at 格式不符合 ISO 格式")

    # 检查 session_id 非空
    if "session_id" in report and not report["session_id"]:
        errors.append("session_id 不能为空")

    # 检查版本链报告合规字段（若包含 version_chain_report）
    if "version_chain_report" in report:
        vcr = report["version_chain_report"]
        if "fields" in vcr:
            for field_name, field_data in vcr["fields"].items():
                if "chain" in field_data:
                    for entry in field_data["chain"]:
                        # 检查必需字段
                        for req in ("version_id", "field", "author_dept", "timestamp"):
                            if req not in entry:
                                errors.append(f"版本链条目缺少字段：{req}（version_id={entry.get('version_id', '?')}）")

    # 检查冲突报告合规字段（若包含 conflict_report）
    if "conflict_report" in report:
        cr = report["conflict_report"]
        if "events" in cr:
            for ev in cr["events"]:
                if "event" not in ev:
                    errors.append("冲突事件缺少 event 字段")

    is_valid = len(errors) == 0
    return {
        "valid": is_valid,
        "errors": errors,
        "warnings": warnings,
        "validated_at": datetime.now().isoformat(),
    }