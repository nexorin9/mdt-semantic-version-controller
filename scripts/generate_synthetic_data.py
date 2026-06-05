#!/usr/bin/env python3
"""
合成数据生成脚本：生成模拟MDT会诊场景的测试数据
用于验证版本链、冲突检测、报告生成等功能
"""
import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional


def generate_version(
    version_id: str,
    field: str,
    opinion_text: str,
    author_dept: str,
    timestamp: str,
    parent_version_id: Optional[str] = None,
    priority_weight: int = 50,
    referenced_by: Optional[str] = None,
) -> dict:
    """生成单个版本记录"""
    return {
        "version_id": version_id,
        "field": field,
        "opinion_text": opinion_text,
        "author_dept": author_dept,
        "timestamp": timestamp,
        "parent_version_id": parent_version_id,
        "priority_weight": priority_weight,
        "referenced_by": referenced_by,
    }


def generate_reference(
    version_id: str, dept: str, decision: str, ref_timestamp: str
) -> dict:
    """生成引用记录"""
    return {
        "version_id": version_id,
        "dept": dept,
        "decision": decision,
        "ref_timestamp": ref_timestamp,
    }


def generate_session_header(
    session_id: str, session_title: str, start_time: str, end_time: str
) -> dict:
    """生成会话头"""
    return {
        "type": "session_header",
        "session_id": session_id,
        "session_title": session_title,
        "start_time": start_time,
        "end_time": end_time,
    }


def generate_intraoperative_frozen_scenario() -> list[dict]:
    """
    术中冰冻病理场景（肝脏手术）
    场景：冰冻报告→正式报告，版本悬空
    时间线：
    - T1: 外科提交初始意见（引用影像科冰冻报告）
    - T2: 影像科提交冰冻报告v1
    - T3: 外科引用影像科冰冻报告v1
    - T4: 影像科提交冰冻报告v2（正式报告，替代v1）→ 悬空引用！
    - T5: 外科提交修订意见（需告警）
    """
    base_time = datetime(2026, 6, 6, 10, 0, 0)
    records = []

    # 会话头
    records.append(
        generate_session_header(
            session_id="<EXAMPLE_SESSION_FROZEN>",
            session_title="肝脏占位病变MDT会诊（术中冰冻）",
            start_time=(base_time - timedelta(minutes=30)).isoformat(),
            end_time=(base_time + timedelta(hours=2)).isoformat(),
        )
    )

    # T1: 外科提交初始意见
    records.append(
        generate_version(
            version_id="surgery_v1.0.0",
            field="surgical_opinion",
            opinion_text="根据术前行CT检查，考虑肝右叶占位，建议术中冰冻病理明确性质。",
            author_dept="外科",
            timestamp=base_time.isoformat(),
            parent_version_id=None,
            priority_weight=60,
            referenced_by=None,
        )
    )

    # T2: 影像科提交冰冻报告v1
    records.append(
        generate_version(
            version_id="radiology_v1.0.0",
            field="radiology_report",
            opinion_text="冰冻回报：肝血管瘤？建议待石蜡明确。",
            author_dept="影像科",
            timestamp=(base_time + timedelta(minutes=15)).isoformat(),
            parent_version_id=None,
            priority_weight=70,
            referenced_by=None,
        )
    )

    # T3: 外科引用影像科冰冻报告v1（手术室护士扫码确认）
    records.append(
        generate_reference(
            version_id="radiology_v1.0.0",
            dept="外科",
            decision="术中冰冻病理已确认采用影像科冰冻报告v1.0.0作为手术依据",
            ref_timestamp=(base_time + timedelta(minutes=20)).isoformat(),
        )
    )

    # T4: 影像科提交冰冻报告v2（正式报告替代v1）→ 悬空引用！
    records.append(
        generate_version(
            version_id="radiology_v2.0.0",
            field="radiology_report",
            opinion_text="【正式报告】肝右叶占位符合血管瘤改变，建议术后定期复查。",
            author_dept="影像科",
            timestamp=(base_time + timedelta(hours=1)).isoformat(),
            parent_version_id="radiology_v1.0.0",
            priority_weight=80,
            referenced_by=None,
        )
    )

    # T5: 外科提交修订意见（时钟偏移场景：外科终端时间比HIS快5分钟）
    clock_offset_time = base_time + timedelta(hours=1, minutes=10)
    records.append(
        generate_version(
            version_id="surgery_v2.0.0",
            field="surgical_opinion",
            opinion_text="根据正式病理报告，调整术后管理方案：无需额外抗感染治疗。",
            author_dept="外科",
            #模拟时钟偏移：设备时间比HIS时间快5分钟
            timestamp=(clock_offset_time + timedelta(minutes=5)).isoformat(),
            parent_version_id="surgery_v1.0.0",
            priority_weight=60,
            referenced_by=None,
        )
    )

    return records


def generate_imaging_revision_scenario() -> list[dict]:
    """
    影像复核场景
    场景：术前CT→术中开腹复核，版本分叉
    时间线：
    - T1: 影像科提交术前CT报告
    - T2: 外科提交术前评估意见
    - T3: 术中开腹，外科发现实际情况与CT不符，提交分支意见
    - T4: 影像科应外科要求提交术中复核意见（分支）
    - T5: 双方版本分叉，需仲裁
    """
    base_time = datetime(2026, 6, 6, 9, 0, 0)
    records = []

    records.append(
        generate_session_header(
            session_id="<EXAMPLE_SESSION_IMAGING>",
            session_title="胃癌术前MDT会诊（影像复核）",
            start_time=(base_time - timedelta(hours=1)).isoformat(),
            end_time=(base_time + timedelta(hours=3)).isoformat(),
        )
    )

    # T1: 影像科提交术前CT报告
    records.append(
        generate_version(
            version_id="radiology_ct_v1.0.0",
            field="ct_report",
            opinion_text="胃窦部肿块，符合胃癌表现，周围淋巴结未见明显肿大。",
            author_dept="影像科",
            timestamp=base_time.isoformat(),
            parent_version_id=None,
            priority_weight=70,
            referenced_by=None,
        )
    )

    # T2: 外科提交术前评估意见
    records.append(
        generate_version(
            version_id="surgery_preop_v1.0.0",
            field="surgical_plan",
            opinion_text="根据CT结果，拟行胃癌根治术（D2淋巴结清扫）。",
            author_dept="外科",
            timestamp=(base_time + timedelta(minutes=30)).isoformat(),
            parent_version_id=None,
            priority_weight=60,
            referenced_by="radiology_ct_v1.0.0",
        )
    )

    # T3: 术中开腹，外科发现实际情况与CT不符，提交分支意见
    intraop_time = base_time + timedelta(hours=2)
    records.append(
        generate_version(
            version_id="surgery_intraop_v1.0.0",
            field="surgical_plan",
            opinion_text="【术中发现】实际肿瘤位置与CT显示不符，侵及浆膜层，调整手术方案为姑息切除+短路手术。",
            author_dept="外科",
            timestamp=intraop_time.isoformat(),
            parent_version_id="surgery_preop_v1.0.0",
            priority_weight=65,
            referenced_by=None,
        )
    )

    # T4: 影像科应外科要求提交术中复核意见（分支）
    records.append(
        generate_version(
            version_id="radiology_intraop_v1.0.0",
            field="ct_report",
            opinion_text="【术中复核】超声探查显示肿块已穿透浆膜，与CT早期评估一致，提示影像分期需修正。",
            author_dept="影像科",
            timestamp=(intraop_time + timedelta(minutes=30)).isoformat(),
            parent_version_id="radiology_ct_v1.0.0",
            priority_weight=75,
            referenced_by="surgery_intraop_v1.0.0",
        )
    )

    # T5: 病理科提交术中快速病理（分支）
    records.append(
        generate_version(
            version_id="pathology_frozen_v1.0.0",
            field="pathology_report",
            opinion_text="【冰冻】低分化腺癌，切缘阳性，建议扩大清扫范围。",
            author_dept="病理科",
            timestamp=(intraop_time + timedelta(minutes=45)).isoformat(),
            parent_version_id=None,
            priority_weight=80,
            referenced_by=None,
        )
    )

    return records


def generate_multi_day_mdt_scenario() -> list[dict]:
    """
    跨天MDT会诊场景
    场景：多科室多天意见，版本分叉+优先级冲突
    时间线：
    - Day1 AM: 影像科提交CT报告
    - Day1 PM: 外科提交初步意见
    - Day2 AM: 病理科收到活检样本
    - Day2 PM: 病理科提交病理报告v1，外科引用
    - Day3 AM: 病理科发现误判，提交病理报告v2（替代v1）→ 悬空引用！
    - Day3 PM: 外科修订意见，多版本优先级冲突
    """
    day1 = datetime(2026, 6, 4, 9, 0, 0)
    day2 = datetime(2026, 6, 5, 9, 0, 0)
    day3 = datetime(2026, 6, 6, 9, 0, 0)
    records = []

    records.append(
        generate_session_header(
            session_id="<EXAMPLE_SESSION_MULTIDAY>",
            session_title="肺部占位病变MDT会诊（跨天多学科）",
            start_time=day1.isoformat(),
            end_time=(day3 + timedelta(hours=6)).isoformat(),
        )
    )

    # Day1 AM: 影像科提交CT报告
    records.append(
        generate_version(
            version_id="radiology_day1_v1.0.0",
            field="ct_report",
            opinion_text="右下肺占位，约2.5cm，边缘毛刺，高度怀疑肺癌。",
            author_dept="影像科",
            timestamp=day1.isoformat(),
            parent_version_id=None,
            priority_weight=70,
            referenced_by=None,
        )
    )

    # Day1 PM: 外科提交初步意见
    records.append(
        generate_version(
            version_id="surgery_day1_v1.0.0",
            field="surgical_opinion",
            opinion_text="高度怀疑恶性，建议胸腔镜下行肺叶切除+淋巴结清扫。",
            author_dept="外科",
            timestamp=(day1 + timedelta(hours=8)).isoformat(),
            parent_version_id=None,
            priority_weight=60,
            referenced_by="radiology_day1_v1.0.0",
        )
    )

    # Day2 AM: 病理科收到活检样本（占位符标注）
    records.append(
        generate_version(
            version_id="pathology_day2_v1.0.0",
            field="biopsy_report",
            opinion_text="【活检接收】已收取<EXAMPLE_BIOPSY_ID>标本，预计24小时出初步报告。",
            author_dept="病理科",
            timestamp=day2.isoformat(),
            parent_version_id=None,
            priority_weight=50,
            referenced_by=None,
        )
    )

    # Day2 PM: 病理科提交病理报告v1，外科引用
    records.append(
        generate_version(
            version_id="pathology_day2_v2.0.0",
            field="pathology_report",
            opinion_text="【初步报告】活检结果：低分化鳞状细胞癌，建议术前新辅助化疗。",
            author_dept="病理科",
            timestamp=(day2 + timedelta(hours=8)).isoformat(),
            parent_version_id="pathology_day2_v1.0.0",
            priority_weight=80,
            referenced_by=None,
        )
    )

    # 外科引用病理报告v1
    records.append(
        generate_reference(
            version_id="pathology_day2_v2.0.0",
            dept="外科",
            decision="已收到病理初步报告，建议待正式报告后制定手术方案",
            ref_timestamp=(day2 + timedelta(hours=9)).isoformat(),
        )
    )

    # Day3 AM: 病理科发现误判，提交病理报告v2（替代v1）→ 悬空引用！
    records.append(
        generate_version(
            version_id="pathology_day3_v1.0.0",
            field="pathology_report",
            opinion_text="【修正报告】经复核免组化结果，修正为：低分化腺癌，建议直接手术",
            author_dept="病理科",
            timestamp=(day3 + timedelta(hours=2)).isoformat(),
            parent_version_id="pathology_day2_v2.0.0",
            priority_weight=85,
            referenced_by=None,
        )
    )

    # Day3 PM: 外科修订意见，多版本优先级冲突
    records.append(
        generate_version(
            version_id="surgery_day3_v1.0.0",
            field="surgical_opinion",
            opinion_text="根据修正病理报告，调整方案：直接行肺叶切除+淋巴结清扫，暂不需新辅助化疗。",
            author_dept="外科",
            timestamp=(day3 + timedelta(hours=6)).isoformat(),
            parent_version_id="surgery_day1_v1.0.0",
            priority_weight=60,
            referenced_by=None,
        )
    )

    return records


def generate_clock_skew_scenario() -> list[dict]:
    """
    时钟偏移场景
    场景：设备时间戳与HIS时间戳不一致，需权威时间戳仲裁
    时间线：
    - T1: 影像科工作站时间准确，提交报告
    - T2: 外科终端时间快3分钟，提交意见（引用影像科报告）
    - T3: HIS服务器时间为准，发现外科提交时间比影像科早2分钟（时钟倒流）
    - T4: 质控办发现异常，需仲裁
    """
    base_time = datetime(2026, 6, 6, 14, 0, 0)
    records = []

    records.append(
        generate_session_header(
            session_id="<EXAMPLE_SESSION_CLOCKSKEW>",
            session_title="时钟偏移测试场景",
            start_time=base_time.isoformat(),
            end_time=(base_time + timedelta(hours=2)).isoformat(),
        )
    )

    # T1: 影像科工作站时间准确
    records.append(
        generate_version(
            version_id="radiology_clock_v1.0.0",
            field="ultrasound_report",
            opinion_text="超声显示肝S8段占位，建议进一步检查。",
            author_dept="影像科",
            # 设备时间：14:00:00 (准确)
            timestamp=base_time.isoformat(),
            parent_version_id=None,
            priority_weight=70,
            referenced_by=None,
        )
    )

    # T2: 外科终端时间快3分钟
    surgery_time_fast = base_time + timedelta(minutes=5)  # 外科认为14:05
    records.append(
        generate_version(
            version_id="surgery_clock_v1.0.0",
            field="clinical_opinion",
            opinion_text="根据超声结果，建议行MRI增强明确诊断。",
            author_dept="外科",
            # 外科终端时间快3分钟：14:05 (实际14:02)
            timestamp=(surgery_time_fast + timedelta(minutes=3)).isoformat(),
            parent_version_id=None,
            priority_weight=60,
            referenced_by="radiology_clock_v1.0.0",
        )
    )

    # T3: HIS服务器时间为准，发现外科提交时间比影像科早2分钟（时钟倒流）
    # HIS记录外科提交时间：14:01:30，实际应为14:04:30
    his_time = base_time + timedelta(minutes=1, seconds=30)
    records.append(
        generate_version(
            version_id="his_record_v1.0.0",
            field="his_timestamp_record",
            opinion_text="【系统记录】外科提交时间戳：14:01:30（HIS时间），实际设备时间：14:04:30",
            author_dept="信息科",
            timestamp=(base_time + timedelta(minutes=3)).isoformat(),
            parent_version_id=None,
            priority_weight=50,
            referenced_by=None,
        )
    )

    # T4: 信息科记录时钟偏移事件
    records.append(
        generate_reference(
            version_id="surgery_clock_v1.0.0",
            dept="信息科",
            decision="时钟偏移检测：外科终端时间快3分钟，已记录供质控办参考",
            ref_timestamp=(base_time + timedelta(minutes=4)).isoformat(),
        )
    )

    return records


def generate_to_jsonl(output_path: str, scenarios: list[str]) -> None:
    """将场景数据输出到JSONL文件"""
    all_records = []

    if "all" in scenarios or "frozen" in scenarios:
        all_records.extend(generate_intraoperative_frozen_scenario())

    if "all" in scenarios or "imaging" in scenarios:
        all_records.extend(generate_imaging_revision_scenario())

    if "all" in scenarios or "multiday" in scenarios:
        all_records.extend(generate_multi_day_mdt_scenario())

    if "all" in scenarios or "clockskew" in scenarios:
        all_records.extend(generate_clock_skew_scenario())

    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with output_file.open("w", encoding="utf-8") as f:
        for record in all_records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"Generated {len(all_records)} records to {output_path}")
    print(f"Scenarios: {', '.join(scenarios)}")


def main():
    parser = argparse.ArgumentParser(
        description="生成MDT会诊合成测试数据",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python scripts/generate_synthetic_data.py --output data/synthetic.jsonl --scenario all
  python scripts/generate_synthetic_data.py --output data/frozen.jsonl --scenario frozen
  python scripts/generate_synthetic_data.py --scenario imaging --output data/imaging.jsonl
        """,
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default="mdt_semantic_version_controller/data/synthetic_scenarios.jsonl",
        help="输出JSONL文件路径 (默认: mdt_semantic_version_controller/data/synthetic_scenarios.jsonl)",
    )
    parser.add_argument(
        "--scenario",
        "-s",
        nargs="+",
        default=["all"],
        choices=["all", "frozen", "imaging", "multiday", "clockskew"],
        help="要生成的场景 (默认: all)",
    )

    args = parser.parse_args()

    # 确定输出路径：相对于当前工作目录
    output_path = args.output
    if not Path(output_path).is_absolute():
        output_path = Path(output_path)

    generate_to_jsonl(str(output_path), args.scenario)


if __name__ == "__main__":
    main()