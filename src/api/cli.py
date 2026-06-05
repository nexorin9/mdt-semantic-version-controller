"""Typer CLI for MDT Semantic Version Controller

Usage:
    mdtvc ingest --input <jsonl_file>
    mdtvc conflict-check --session <session_id>
    mdtvc report --session <session_id> --format <json|html> --output <path>
    mdtvc version --session <session_id> --field <field>
    mdtvc config --show
    mdtvc config --validate
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer

# Import from project modules
from ..version_chain.engine import (
    create_version as engine_create_version,
    get_version_chain as engine_get_version_chain,
    get_latest_version as engine_get_latest_version,
    register_reference as engine_register_reference,
    sync_from_storage,
)
from ..version_chain import storage as storage_module
from ..version_chain.storage import init_db, save_version, save_reference
from ..conflict_detector.detector import get_dangling_events, generate_dangling_report
from ..audit_reporter.reporter import AuditReporter
from ..priority_arbiter.config_loader import get_default_loader


# CLI app
app = typer.Typer(
    name="mdtvc",
    help="MDT Semantic Version Controller CLI",
    add_completion=False,
)

# Version info
__version__ = "1.0.0"


def _load_jsonl(file_path: str) -> list[dict]:
    """Load and parse a JSONL file.

    Args:
        file_path: Path to JSONL file

    Returns:
        List of parsed JSON objects

    Raises:
        FileNotFoundError: If file doesn't exist
        ValueError: If file contains invalid JSON
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {file_path}")

    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"文件 {file_path} 第 {line_num} 行 JSON 解析失败: {e}")
    return records


def _parse_timestamp(ts: str) -> datetime:
    """Parse timestamp from string, supporting multiple formats."""
    formats = [
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(ts, fmt)
        except ValueError:
            continue
    # Try ISO format
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00").replace("+00:00", ""))
    except ValueError:
        pass
    raise ValueError(f"无法解析时间戳: {ts}")


@app.command()
def ingest(
    input: str = typer.Option(..., "--input", "-i", help="输入的 JSONL 文件路径"),
    db_path: Optional[str] = typer.Option(None, "--db", help="数据库路径（可选，默认使用 ./data/mdtvc.db）"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="显示详细输出"),
) -> None:
    """批量导入 MDT 会诊日志（JSONL 格式）

    JSONL 每行格式：
    {
        "session_id": "<EXAMPLE_SESSION_ID>",
        "field": "radiology",
        "opinion_text": "影像显示肝右叶有占位",
        "author_dept": "影像科",
        "timestamp": "2026-06-06T10:00:00",
        "parent_version_id": null,
        "priority_weight": 1.0,
        "action": "create_version" | "register_reference",
        "reference": { "dept": "外科", "decision": "同意影像学建议", "ref_timestamp": "..." }  // 可选
    }
    """
    if db_path:
        from ..version_chain import storage as storage_module
        storage_module.set_db_path(db_path)

    typer.echo(f"开始导入 JSONL 文件: {input}")

    # Initialize database
    init_db()

    records = _load_jsonl(input)
    if not records:
        typer.echo("警告: 文件为空或只包含空行")
        return

    success_count = 0
    error_count = 0

    for idx, record in enumerate(records, 1):
        try:
            action = record.get("action", "create_version")

            if action == "create_version":
                version = engine_create_version(
                    session_id=record["session_id"],
                    field=record["field"],
                    opinion_text=record["opinion_text"],
                    author_dept=record["author_dept"],
                    timestamp=_parse_timestamp(record["timestamp"]),
                    parent_version_id=record.get("parent_version_id"),
                    priority_weight=record.get("priority_weight", 1.0),
                    version_id=record.get("version_id"),
                )
                save_version(version, record["session_id"])
                if verbose:
                    typer.echo(f"  [{idx}] 创建版本: {version.version_id}")

            elif action == "register_reference":
                ref = engine_register_reference(
                    version_id=record["version_id"],
                    dept=record["reference"]["dept"],
                    decision=record["reference"]["decision"],
                    ref_timestamp=_parse_timestamp(record["reference"]["ref_timestamp"]),
                )
                save_reference(ref, record["version_id"])
                if verbose:
                    typer.echo(f"  [{idx}] 登记引用: {record['version_id']} -> {record['reference']['dept']}")

            else:
                typer.echo(f"  [{idx}] 警告: 未知 action '{action}'，跳过", err=True)
                error_count += 1
                continue

            success_count += 1

        except Exception as e:
            typer.echo(f"  [{idx}] 错误: {e}", err=True)
            error_count += 1

    typer.echo(f"\n导入完成: {success_count} 成功, {error_count} 失败")


@app.command()
def conflict_check(
    session: str = typer.Option(..., "--session", "-s", help="会话 ID"),
    format: str = typer.Option("text", "--format", "-f", help="输出格式: text, json, detailed"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="显示详细输出"),
) -> None:
    """检测某会话的悬空引用"""
    # Sync from SQLite to in-memory engine
    sync_from_storage(storage_module)

    typer.echo(f"检测会话 {session} 的悬空引用...\n")

    events = get_dangling_events(session)

    if not events:
        typer.echo("未检测到悬空引用事件。")
        return

    if format == "json":
        report = generate_dangling_report(events)
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
    elif format == "detailed":
        for i, event in enumerate(events, 1):
            typer.echo(f"=== 悬空事件 {i} ===")
            typer.echo(f"  旧版本: {event.old_version.version_id}")
            typer.echo(f"  新版本: {event.new_version.version_id}")
            typer.echo(f"  字段: {event.field}")
            typer.echo(f"  时间差: {event.time_delta_seconds:.0f} 秒")
            typer.echo(f"  术中场景: {'是' if event.is_intraoperative else '否'}")
            typer.echo(f"  引用决策: {event.referencing_decision.dept} - {event.referencing_decision.decision}")
            typer.echo(f"  引用时间: {event.referencing_decision.ref_timestamp.isoformat()}")
            typer.echo()
    else:  # text
        typer.echo(f"共检测到 {len(events)} 个悬空引用事件:\n")
        for i, event in enumerate(events, 1):
            marker = "[术中]" if event.is_intraoperative else ""
            typer.echo(f"{i}. {marker} {event.old_version.version_id} -> {event.new_version.version_id}")
            typer.echo(f"   字段: {event.field} | 时间差: {event.time_delta_seconds:.0f}s | 引用方: {event.referencing_decision.dept}")


@app.command()
def report(
    session: str = typer.Option(..., "--session", "-s", help="会话 ID"),
    format: str = typer.Option("json", "--format", "-f", help="输出格式: json, html, both"),
    output: Optional[str] = typer.Option(None, "--output", "-o", help="输出文件路径（可选）"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="显示详细输出"),
) -> None:
    """生成某会话的合规举证报告"""
    # Sync from SQLite to in-memory engine
    sync_from_storage(storage_module)

    typer.echo(f"生成会话 {session} 的报告...\n")

    reporter = AuditReporter(session)

    if format == "json":
        json_report = reporter.generate_version_chain_report()
        if output:
            reporter.export_to_json(session, output)
            typer.echo(f"JSON 报告已保存到: {output}")
        else:
            typer.echo(json.dumps(json_report, ensure_ascii=False, indent=2))

    elif format == "html":
        html_report = reporter.generate_html_report()
        if output:
            reporter.export_to_html(session, output)
            typer.echo(f"HTML 报告已保存到: {output}")
        else:
            typer.echo(html_report)

    elif format == "both":
        if not output:
            # Use session_id as base name
            output_base = f"./data/report_{session}"
        else:
            output_base = output

        json_path = f"{output_base}.json"
        html_path = f"{output_base}.html"

        reporter.export_to_json(session, json_path)
        reporter.export_to_html(session, html_path)

        typer.echo(f"JSON 报告: {json_path}")
        typer.echo(f"HTML 报告: {html_path}")

    else:
        typer.echo(f"未知格式: {format}，支持的格式: json, html, both", err=True)
        raise typer.Exit(1)


@app.command()
def version(
    session: str = typer.Option(..., "--session", "-s", help="会话 ID"),
    field: str = typer.Option(None, "--field", "-f", help="字段名（可选，不提供则显示所有字段）"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="显示详细输出"),
) -> None:
    """查询某会话的版本链"""
    # Sync from SQLite to in-memory engine
    sync_from_storage(storage_module)

    from ..version_chain.engine import get_session

    sess = get_session(session)
    if sess is None:
        typer.echo(f"会话不存在: {session}")
        raise typer.Exit(1)

    if field:
        # Query specific field
        chain = engine_get_version_chain(session, field)
        if not chain:
            typer.echo(f"会话 {session} 中字段 '{field}' 无版本记录")
            raise typer.Exit(0)

        typer.echo(f"字段 '{field}' 的版本链（共 {len(chain)} 个版本）:\n")
        for i, v in enumerate(chain, 1):
            marker = " [最新]" if v == engine_get_latest_version(session, field) else ""
            parent_info = f" <- {v.parent_version_id}" if v.parent_version_id else ""
            typer.echo(f"  {i}. {v.version_id}{parent_info}{marker}")
            if verbose:
                typer.echo(f"      科室: {v.author_dept} | 时间: {v.timestamp.isoformat()} | 权重: {v.priority_weight}")
                typer.echo(f"      内容: {v.opinion_text[:60]}...")
    else:
        # Show all fields
        fields = sess.fields()
        if not fields:
            typer.echo(f"会话 {session} 无版本记录")
            raise typer.Exit(0)

        typer.echo(f"会话 {session} 的所有字段版本链:\n")
        for f in fields:
            chain = engine_get_version_chain(session, f)
            latest = engine_get_latest_version(session, f)
            typer.echo(f"  字段: {f} ({len(chain)} 个版本)")
            for v in chain:
                marker = " *" if v == latest else ""
                parent_info = f" <- {v.parent_version_id}" if v.parent_version_id else ""
                typer.echo(f"    - {v.version_id}{parent_info}{marker}")


@app.command()
def config(
    action: str = typer.Argument(..., help="操作: show, validate"),
    config_path: Optional[str] = typer.Option(None, "--config", "-c", help="配置文件路径"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="显示详细输出"),
) -> None:
    """显示或验证配置"""
    if config_path is None:
        # Use default path
        config_path = "./config.yaml"

    if action == "show":
        try:
            loader = get_default_loader()
            cfg = loader.load_yaml_config(config_path)
            typer.echo(f"配置文件: {config_path}")
            typer.echo(f"优先级规则数: {len(cfg.priority_rules)}")
            typer.echo(f"科室映射数: {len(cfg.dept_mapping)}")
            typer.echo(f"告警阈值:")
            typer.echo(f"  悬空窗口: {cfg.alert_thresholds.dangling_reference_window_seconds}s")
            typer.echo(f"  术中窗口: {cfg.alert_thresholds.intraoperative_window_seconds}s")
            typer.echo(f"  告警频率: {cfg.alert_thresholds.alert_rate_limit_per_minute}次/分钟")
            typer.echo(f"时间戳偏好: {cfg.authoritative_timestamp_preference.preferred_order}")

            if verbose:
                typer.echo("\n优先级规则详情:")
                for rule in cfg.priority_rules:
                    typer.echo(f"  {rule.dept}: base={rule.base_weight}")
                    if rule.override_conditions:
                        typer.echo(f"    override: {rule.override_conditions}")
                    if rule.exceptions:
                        typer.echo(f"    exceptions: {rule.exceptions}")

                typer.echo("\n科室映射详情:")
                for dept in cfg.dept_mapping:
                    typer.echo(f"  {dept.dept_name} -> {dept.dept_id}")

        except Exception as e:
            typer.echo(f"加载配置失败: {e}", err=True)
            raise typer.Exit(1)

    elif action == "validate":
        try:
            import yaml as yaml_module
            from pathlib import Path

            path = Path(config_path)
            if not path.exists():
                typer.echo(f"配置文件不存在: {config_path}", err=True)
                raise typer.Exit(1)

            with open(config_path, "r", encoding="utf-8") as f:
                raw_config = yaml_module.safe_load(f)

            if raw_config is None:
                typer.echo(f"配置文件为空: {config_path}", err=True)
                raise typer.Exit(1)

            # Validate raw config using ConfigLoader.validate_config (expects dict, not AppConfig)
            loader = get_default_loader()
            errors = loader.validate_config(raw_config)

            if not errors:
                typer.echo(f"配置文件 {config_path} 验证通过!")
            else:
                typer.echo(f"配置文件 {config_path} 验证失败:")
                for err in errors:
                    typer.echo(f"  - {err}")
                raise typer.Exit(1)

        except Exception as e:
            typer.echo(f"验证失败: {e}", err=True)
            raise typer.Exit(1)

    else:
        typer.echo(f"未知操作: {action}，支持的操作为: show, validate", err=True)
        raise typer.Exit(1)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(None, "--version", "-V", help="显示版本信息"),
) -> None:
    """MDT Semantic Version Controller CLI

    用于管理 MDT 多学科会诊的意见版本链、冲突检测和报告生成。
    """
    if version:
        typer.echo(f"mdtvc version {__version__}")
        raise typer.Exit(0)

    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


if __name__ == "__main__":
    app()