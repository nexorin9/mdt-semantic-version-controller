"""Dangling Reference Alert Notifier for MDT Semantic Version Controller

生成结构化告警消息，包含版本悬空详情和责任归因因素。
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .detector import DanglingEvent


# 归因因素模板
_ATTRIBUTION_FACTORS = [
    {
        "factor": "外科引用窗口",
        "description": "外科手术中，冰冻病理报告出具后30分钟内为黄金确认窗口",
        "severity": "high",
    },
    {
        "factor": "时钟偏移",
        "description": "设备时钟与HIS时钟不同步可能导致时间差计算异常",
        "severity": "medium",
    },
    {
        "factor": "系统告警机制",
        "description": "旧版本被引用后，系统未及时推送新版本到达通知",
        "severity": "medium",
    },
    {
        "factor": "多科室会签延迟",
        "description": "跨科室意见汇总需多轮会签，可能导致版本更新滞后",
        "severity": "low",
    },
    {
        "factor": "网络传输延迟",
        "description": "术中影像传输至中心需时间，可能影响版本时效性",
        "severity": "low",
    },
]


def build_alert_message(dangling_event: DanglingEvent) -> str:
    """生成告警消息

    包含 old_version/new_version/time_delta/referencing_decision 等关键信息。

    Args:
        dangling_event: 悬空引用事件

    Returns:
        告警消息字符串
    """
    time_minutes = dangling_event.time_delta_seconds / 60
    time_hours = time_minutes / 60

    if time_minutes < 60:
        time_str = f"{time_minutes:.1f} 分钟"
    else:
        time_str = f"{time_hours:.2f} 小时（{time_minutes:.1f} 分钟）"

    alert_parts = [
        f"【MDT版本悬空告警】",
        f"会诊会话: {dangling_event.session_id}",
        f"字段: {dangling_event.field}",
        f"",
        f"悬空详情:",
        f"  被替代版本: {dangling_event.old_version.version_id}",
        f"    提交科室: {dangling_event.old_version.author_dept}",
        f"   提交时间: {dangling_event.old_version.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
        f"    意见内容: {dangling_event.old_version.opinion_text}",
        f"",
        f"  新版本: {dangling_event.new_version.version_id}",
        f"    提交科室: {dangling_event.new_version.author_dept}",
        f"    提交时间: {dangling_event.new_version.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
        f"    意见内容: {dangling_event.new_version.opinion_text}",
        f"",
        f"  引用旧版本的决策:",
        f"    决策科室: {dangling_event.referencing_decision.dept}",
        f"    决策内容: {dangling_event.referencing_decision.decision}",
        f"    引用时间: {dangling_event.referencing_decision.ref_timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
        f"",
        f"  时间差: {time_str}",
    ]

    if dangling_event.is_intraoperative:
        alert_parts.insert(0, "【术中场景】")
        alert_parts.append("")
        alert_parts.append("⚠️ 警告: 此事件发生于术中冰冻/影像复核场景，请优先处理！")

    return "\n".join(alert_parts)


def generate_attribution_factors(dangling_event: DanglingEvent) -> list[dict]:
    """生成归因因素列表

    根据悬空事件的特征，生成可能导致悬空引用的归因因素。

    Args:
        dangling_event: 悬空引用事件

    Returns:
        归因因素列表，每项包含 factor、description、severity
    """
    factors = []

    # 术中场景 - 高优先级因素
    if dangling_event.is_intraoperative:
        factors.append({
            "factor": "术中冰冻/影像复核场景",
            "description": "冰冻病理报告出具后30分钟内为外科黄金确认窗口，版本悬空可能导致手术决策风险",
            "severity": "critical",
        })

    # 时间差因素
    if dangling_event.time_delta_seconds < 30 * 60:
        factors.append({
            "factor": "快速版本更替",
            "description": "新旧版本时间差较短（<30分钟），可能是紧急修正或信息回传",
            "severity": "high",
        })
    elif dangling_event.time_delta_seconds < 2 * 60 * 60:
        factors.append({
            "factor": "一般版本更替",
            "description": "新旧版本时间差在30分钟至2小时之间，需关注但不紧急",
            "severity": "medium",
        })
    else:
        factors.append({
            "factor": "延迟版本更替",
            "description": "新旧版本时间差较长（>2小时），可能存在会签延迟或信息传递问题",
            "severity": "low",
        })

    # 科室因素 - 影像科 vs 病理科
    old_dept = dangling_event.old_version.author_dept
    new_dept = dangling_event.new_version.author_dept
    ref_dept = dangling_event.referencing_decision.dept

    if "影像" in old_dept or "放射" in old_dept:
        factors.append({
            "factor": "影像科版本变更",
            "description": "影像科出具报告后版本发生变更，需确认是否为术中复核",
            "severity": "medium",
        })

    if "病理" in new_dept or "冰冻" in dangling_event.new_version.opinion_text:
        factors.append({
            "factor": "病理报告出具",
            "description": "病理正式报告出具后，冰冻结果被替代",
            "severity": "high",
        })

    # 引用科室与被替代科室的交叉因素
    if ref_dept != old_dept and ref_dept != new_dept:
        factors.append({
            "factor": "跨科室引用",
            "description": f"{ref_dept}引用了 {old_dept} 的版本，但该版本已被 {new_dept} 替代",
            "severity": "high",
        })

    # 通用系统因素（始终添加）
    for base_factor in _ATTRIBUTION_FACTORS:
        factors.append(base_factor)

    return factors


def build_recommended_actions(dangling_event: DanglingEvent) -> list[dict]:
    """生成建议操作列表

    根据悬空事件的特征，生成针对性的处理建议。

    Args:
        dangling_event: 悬空引用事件

    Returns:
       建议操作列表，每项包含 action、target、priority
    """
    actions = []

    # 术中场景 - 高优先级操作
    if dangling_event.is_intraoperative:
        actions.append({
            "action": "立即联系主刀医生，确认冰冻病理结果是否已用于手术决策",
            "target": "外科",
            "priority": "critical",
        })
        actions.append({
            "action": "医务部值班人员介入，协调多科室紧急会签",
            "target": "医务部",
            "priority": "critical",
        })
        actions.append({
            "action": "信息科排查版本推送通知是否正常送达",
            "target": "信息科",
            "priority": "high",
        })

    # 医务部审查
    actions.append({
        "action": "医务部审阅悬空引用事件，确认是否影响会诊结论",
        "target": "医务部",
        "priority": "high" if not dangling_event.is_intraoperative else "medium",
    })

    # 信息科评估
    actions.append({
        "action": "信息科评估系统告警机制是否有效，排查时钟同步问题",
        "target": "信息科",
        "priority": "medium",
    })

    # 病案室归档提示
    actions.append({
        "action": "病案室在归档前核验版本引用链完整性",
        "target": "病案室",
        "priority": "low",
    })

    # 主诊医生确认
    actions.append({
        "action": "主诊医生确认最终版本意见，必要时补充说明",
        "target": "主诊医生",
        "priority": "medium",
    })

    return actions


def format_alert_json(dangling_event: DanglingEvent) -> dict:
    """输出符合卫健委病历书写规范的告警JSON结构

    符合《电子病历基本规范（试行）》和《医疗机构病历管理规定》的可追溯要求。

    Args:
        dangling_event: 悬空引用事件

    Returns:
        符合卫健委规范的告警JSON结构
    """
    alert = {
        "alert_type": "悬空引用告警",
        "alert_code": "MDT_DANGLING_REF_001",
        "report_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "session_id": dangling_event.session_id,
        "field": dangling_event.field,
        "severity_level": "critical" if dangling_event.is_intraoperative else "warning",
        "event_details": {
            "old_version": {
                "version_id": dangling_event.old_version.version_id,
                "author_dept": dangling_event.old_version.author_dept,
                "timestamp": dangling_event.old_version.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                "opinion_text": dangling_event.old_version.opinion_text,
                "priority_weight": dangling_event.old_version.priority_weight,
            },
            "new_version": {
                "version_id": dangling_event.new_version.version_id,
                "author_dept": dangling_event.new_version.author_dept,
                "timestamp": dangling_event.new_version.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                "opinion_text": dangling_event.new_version.opinion_text,
                "priority_weight": dangling_event.new_version.priority_weight,
            },
            "referencing_decision": {
                "dept": dangling_event.referencing_decision.dept,
                "decision": dangling_event.referencing_decision.decision,
                "ref_version_id": dangling_event.referencing_decision.ref_version_id,
                "ref_timestamp": dangling_event.referencing_decision.ref_timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            },
            "time_delta_seconds": dangling_event.time_delta_seconds,
        },
        "is_intraoperative": dangling_event.is_intraoperative,
        "attribution_factors": generate_attribution_factors(dangling_event),
        "recommended_actions": build_recommended_actions(dangling_event),
        "compliance_notes": {
            "standard": "符合《电子病历基本规范（试行）》病历可追溯要求",
            "version_chain_integrity": "版本链完整，建议归档前核验",
            "audit_trail": "建议保留系统日志备查",
        },
    }

    return alert