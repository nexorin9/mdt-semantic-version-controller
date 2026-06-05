#!/usr/bin/env python3
"""Configuration validation tool for MDT Semantic Version Controller.

Validates config.yaml syntax and completeness against the expected schema.

Usage:
    python scripts/validate_config.py --config config.yaml
    python scripts/validate_config.py --config config.yaml --verbose
"""

import argparse
import pathlib
import sys
from typing import Optional

import yaml


def validate_yaml_syntax(config_path: str) -> tuple[bool, Optional[str]]:
    """Validate YAML syntax.

    Args:
        config_path: Path to the YAML config file.

    Returns:
        Tuple of (is_valid, error_message).
    """
    path = pathlib.Path(config_path)
    if not path.exists():
        return False, f"配置文件不存在: {config_path}"

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            yaml.safe_load(f)
        return True, None
    except yaml.YAMLError as e:
        return False, f"YAML语法错误: {e}"
    except Exception as e:
        return False, f"读取配置文件失败: {e}"


def validate_required_fields(config: dict) -> list[str]:
    """Validate that all required top-level fields are present.

    Args:
        config: Parsed config dictionary.

    Returns:
        List of error messages (empty if valid).
    """
    errors = []
    required_fields = ["priority_rules", "dept_mapping", "alert_thresholds"]

    for field in required_fields:
        if field not in config:
            errors.append(f"缺少必填字段: {field}")
        elif not isinstance(config[field], dict):
            errors.append(f"字段 {field} 必须为字典类型")

    return errors


def validate_dept_mapping(config: dict) -> list[str]:
    """Validate department mapping completeness.

    Args:
        config: Parsed config dictionary.

    Returns:
        List of error messages (empty if valid).
    """
    errors = []
    dept_mapping = config.get("dept_mapping", {})

    if not isinstance(dept_mapping, dict):
        return errors  # Already caught by validate_required_fields

    for dept_name, mapping_data in dept_mapping.items():
        if isinstance(mapping_data, str):
            continue  # Simple format: just dept_id
        elif isinstance(mapping_data, dict):
            if "dept_id" not in mapping_data:
                errors.append(f"科室 '{dept_name}' 缺少 dept_id 字段")
            if not isinstance(mapping_data.get("dept_id"), str):
                errors.append(f"科室 '{dept_name}' 的 dept_id 必须为字符串")
        else:
            errors.append(f"科室 '{dept_name}' 的映射格式无效（期望字典或字符串）")

    return errors


def validate_priority_rules(config: dict) -> list[str]:
    """Validate priority rules format and content.

    Args:
        config: Parsed config dictionary.

    Returns:
        List of error messages (empty if valid).
    """
    errors = []
    priority_rules = config.get("priority_rules", {})

    if not isinstance(priority_rules, dict):
        return errors  # Already caught by validate_required_fields

    for dept_name, rule_data in priority_rules.items():
        if not isinstance(rule_data, dict):
            errors.append(f"科室 '{dept_name}' 的规则必须是字典类型")
            continue

        # Validate base_weight
        if "base_weight" not in rule_data:
            errors.append(f"科室 '{dept_name}' 缺少 base_weight 字段")
        else:
            base_weight = rule_data.get("base_weight")
            if not isinstance(base_weight, (int, float)):
                errors.append(f"科室 '{dept_name}' 的 base_weight 必须是数字")
            elif base_weight < 0 or base_weight > 200:
                errors.append(f"科室 '{dept_name}' 的 base_weight 超出合理范围 [0, 200]")

        # Validate override_conditions
        override_conditions = rule_data.get("override_conditions", [])
        if not isinstance(override_conditions, list):
            errors.append(f"科室 '{dept_name}' 的 override_conditions必须是列表")
        else:
            for i, oc in enumerate(override_conditions):
                if not isinstance(oc, dict):
                    errors.append(
                        f"科室 '{dept_name}' 的 override_conditions[{i}] 必须是字典类型"
                    )
                    continue
                if "condition_type" not in oc:
                    errors.append(
                        f"科室 '{dept_name}' 的 override_conditions[{i}] 缺少 condition_type"
                    )
                if "weight_delta" not in oc:
                    errors.append(
                        f"科室 '{dept_name}' 的 override_conditions[{i}] 缺少 weight_delta"
                    )
                elif not isinstance(oc.get("weight_delta"), (int, float)):
                    errors.append(
                        f"科室 '{dept_name}' 的 override_conditions[{i}] 的 weight_delta 必须是数字"
                    )

        # Validate exceptions
        exceptions = rule_data.get("exceptions", [])
        if not isinstance(exceptions, list):
            errors.append(f"科室 '{dept_name}' 的 exceptions 必须是列表")
        else:
            for i, exc in enumerate(exceptions):
                if not isinstance(exc, dict):
                    errors.append(
                        f"科室 '{dept_name}' 的 exceptions[{i}] 必须是字典类型"
                    )
                    continue
                if "context" not in exc:
                    errors.append(
                        f"科室 '{dept_name}' 的 exceptions[{i}] 缺少 context"
                    )
                if "weight_delta" not in exc:
                    errors.append(
                        f"科室 '{dept_name}' 的 exceptions[{i}] 缺少 weight_delta"
                    )
                elif not isinstance(exc.get("weight_delta"), (int, float)):
                    errors.append(
                        f"科室 '{dept_name}' 的 exceptions[{i}] 的 weight_delta 必须是数字"
                    )

    return errors


def validate_alert_thresholds(config: dict) -> list[str]:
    """Validate alert thresholds format and values.

    Args:
        config: Parsed config dictionary.

    Returns:
        List of error messages (empty if valid).
    """
    errors = []
    alert_thresholds = config.get("alert_thresholds", {})

    if not isinstance(alert_thresholds, dict):
        return errors

    # Validate time window values
    time_fields = [
        "dangling_reference_window_seconds",
        "intraoperative_window_seconds",
        "clock_skew_tolerance_seconds",
    ]
    for field in time_fields:
        value = alert_thresholds.get(field)
        if value is not None and not isinstance(value, int):
            errors.append(f"alert_thresholds.{field} 必须是整数")
        elif isinstance(value, int) and value <= 0:
            errors.append(f"alert_thresholds.{field} 必须大于 0")

    # Validate rate limit
    rate_limit = alert_thresholds.get("alert_rate_limit_per_minute")
    if rate_limit is not None and not isinstance(rate_limit, int):
        errors.append("alert_thresholds.alert_rate_limit_per_minute 必须是整数")
    elif isinstance(rate_limit, int) and rate_limit <= 0:
        errors.append("alert_thresholds.alert_rate_limit_per_minute 必须大于 0")

    return errors


def run_validation(config_path: str, verbose: bool = False) -> bool:
    """Run all validations and output results.

    Args:
        config_path: Path to the config file.
        verbose: Whether to print detailed output.

    Returns:
        True if all validations pass, False otherwise.
    """
    print(f"开始验证配置文件: {config_path}")
    print("=" * 60)

    all_passed = True
    config: Optional[dict] = None

    # Step 1: YAML syntax validation
    print("\n[1/5] 验证 YAML 语法...")
    syntax_valid, syntax_error = validate_yaml_syntax(config_path)
    if syntax_valid:
        print("  ✓ YAML 语法正确")
    else:
        print(f"  ✗ YAML 语法错误: {syntax_error}")
        all_passed = False
        print("\n验证终止（YAML 语法错误）")
        return False

    # Load config for further validation
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)
        if config is None:
            print("  ✗ 配置文件为空")
            all_passed = False
            return False
    except Exception as e:
        print(f"  ✗ 读取配置文件失败: {e}")
        all_passed = False
        return False

    # Step 2: Required fields validation
    print("\n[2/5] 验证必填字段...")
    required_errors = validate_required_fields(config)
    if not required_errors:
        print("  ✓ 所有必填字段存在")
        if verbose:
            for field in ["priority_rules", "dept_mapping", "alert_thresholds"]:
                if field in config:
                    print(f"    - {field}: {len(config[field])} 个条目")
    else:
        for err in required_errors:
            print(f"  ✗ {err}")
        all_passed = False

    # Step 3: Department mapping validation
    print("\n[3/5] 验证科室映射...")
    dept_errors = validate_dept_mapping(config)
    if not dept_errors:
        print("  ✓ 科室映射格式正确")
        if verbose:
            for dept_name in config.get("dept_mapping", {}):
                print(f"    - {dept_name}")
    else:
        for err in dept_errors:
            print(f"  ✗ {err}")
        all_passed = False

    # Step 4: Priority rules validation
    print("\n[4/5] 验证优先级规则...")
    rule_errors = validate_priority_rules(config)
    if not rule_errors:
        print("  ✓ 优先级规则格式正确")
        if verbose:
            for dept_name, rule_data in config.get("priority_rules", {}).items():
                base = rule_data.get("base_weight", "N/A")
                oc_count = len(rule_data.get("override_conditions", []))
                exc_count = len(rule_data.get("exceptions", []))
                print(f"    - {dept_name}: base_weight={base}, "
                      f"override_conditions={oc_count}, exceptions={exc_count}")
    else:
        for err in rule_errors:
            print(f"  ✗ {err}")
        all_passed = False

    # Step 5: Alert thresholds validation
    print("\n[5/5] 验证告警阈值...")
    threshold_errors = validate_alert_thresholds(config)
    if not threshold_errors:
        print("  ✓ 告警阈值格式正确")
        if verbose:
            thresholds = config.get("alert_thresholds", {})
            for key, value in thresholds.items():
                print(f"    - {key}: {value}")
    else:
        for err in threshold_errors:
            print(f"  ✗ {err}")
        all_passed = False

    # Summary
    print("\n" + "=" * 60)
    if all_passed:
        print("验证结果: ✓ 全部通过")
        return True
    else:
        print("验证结果: ✗ 存在错误")
        return False


def main():
    parser = argparse.ArgumentParser(
        prog="python scripts/validate_config.py",
        description="验证 MDT 语义版本控制器的配置文件",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python scripts/validate_config.py --config config.yaml
  python scripts/validate_config.py --config config.yaml --verbose
  python scripts/validate_config.py --config ./config.yaml --verbose
        """,
    )
    parser.add_argument(
        "--config",
        "-c",
        required=True,
        help="配置文件路径",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="显示详细输出",
    )
    args = parser.parse_args()

    passed = run_validation(args.config, args.verbose)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()