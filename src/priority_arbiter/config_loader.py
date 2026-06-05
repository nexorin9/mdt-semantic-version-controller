"""Configuration Loader for MDT Semantic Version Controller

加载和管理优先级规则、科室映射、告警阈值等配置。
"""

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import yaml


@dataclass
class DeptMapping:
    """科室映射配置"""
    dept_name: str           # 科室名称，如 "影像科"
    dept_id: str # 科室ID，如 "DEPT_004"
    dept_code: Optional[str] = None  # 科室编码（可选）


@dataclass
class AlertThresholds:
    """告警阈值配置"""
    dangling_reference_window_seconds: int = 1800  # 默认30分钟
    intraoperative_window_seconds: int = 1800       # 术中窗口30分钟
    alert_rate_limit_per_minute: int = 1            # 同一会话1分钟内最多1条告警
    clock_skew_tolerance_seconds: int = 300 # 时钟偏移容差5分钟


@dataclass
class AuthoritativeTimestampPreference:
    """权威时间戳优先级配置"""
    preferred_order: list[str]  # 优先级顺序，如 ["device", "his", "manual"]


@dataclass
class ReportFormatConfig:
    """报告格式配置"""
    compliance_standard: str = "ws445_2010"  # 卫健委电子病历基本规范（2010版）
    include_hmac: bool = True
    include_audit_log: bool = True
    html_template: str = "report_template.html"


@dataclass
class AppConfig:
    """完整应用配置"""
    priority_rules: dict
    dept_mapping: dict[str, DeptMapping]
    alert_thresholds: AlertThresholds
    authoritative_timestamp_preference: AuthoritativeTimestampPreference
    report_format: ReportFormatConfig

    def get_dept_id(self, dept_name: str) -> Optional[str]:
        """根据科室名称获取科室ID"""
        mapping = self.dept_mapping.get(dept_name)
        return mapping.dept_id if mapping else None


class ConfigLoader:
    """配置加载器

    支持从YAML文件加载配置，并提供热更新能力。
    """

    def __init__(self, config_path: Optional[str] = None):
        """初始化配置加载器

        Args:
            config_path: 配置文件路径
        """
        self.config_path = config_path
        self._config: Optional[AppConfig] = None
        self._watcher: Optional[threading.Thread] = None
        self._watcher_active = False

    def load_yaml_config(self, config_path: str) -> AppConfig:
        """从YAML文件加载完整配置

        Args:
            config_path: YAML配置文件路径

        Returns:
            AppConfig 配置对象

        Raises:
            FileNotFoundError: 配置文件不存在
            yaml.YAMLError: YAML格式错误
        """
        import pathlib
        path = pathlib.Path(config_path)
        if not path.exists():
            raise FileNotFoundError(f"配置文件不存在: {config_path}")

        with open(config_path, "r", encoding="utf-8") as f:
            raw_config = yaml.safe_load(f)

        if raw_config is None:
            raise ValueError(f"配置文件为空: {config_path}")

        self._config = self._build_config(raw_config)
        return self._config

    def _build_config(self, raw_config: dict) -> AppConfig:
        """构建AppConfig对象"""
        priority_rules = self.load_priority_rules(raw_config)
        dept_mapping = self.load_dept_mapping(raw_config)
        alert_thresholds = self.load_alert_thresholds(raw_config)
        ts_preference = self.load_timestamp_preference(raw_config)
        report_format = self.load_report_format(raw_config)

        return AppConfig(
            priority_rules=priority_rules,
            dept_mapping=dept_mapping,
            alert_thresholds=alert_thresholds,
            authoritative_timestamp_preference=ts_preference,
            report_format=report_format,
        )

    def load_priority_rules(self, config: dict) -> dict:
        """从配置字典中加载优先级规则

        Args:
            config: 原始配置字典

        Returns:
            科室名 -> PriorityRule 字典（与rules_engine.load_rules格式兼容）
        """
        from .rules_engine import PriorityRule, OverrideCondition

        priority_rules = config.get("priority_rules", {})
        rules = {}

        for dept, rule_data in priority_rules.items():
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

        return rules

    def load_dept_mapping(self, config: dict) -> dict[str, DeptMapping]:
        """加载科室映射（科室名→科室ID）

        Args:
            config: 原始配置字典

        Returns:
            科室名 -> DeptMapping 字典
        """
        dept_map = config.get("dept_mapping", {})
        result = {}

        for dept_name, mapping_data in dept_map.items():
            if isinstance(mapping_data, str):
                # 简化格式：直接是科室ID
                result[dept_name] = DeptMapping(dept_name=dept_name, dept_id=mapping_data)
            elif isinstance(mapping_data, dict):
                # 完整格式：包含dept_id和可选的dept_code
                result[dept_name] = DeptMapping(
                    dept_name=dept_name,
                    dept_id=mapping_data["dept_id"],
                    dept_code=mapping_data.get("dept_code"),
                )

        return result

    def load_alert_thresholds(self, config: dict) -> AlertThresholds:
        """加载告警阈值

        Args:
            config: 原始配置字典

        Returns:
            AlertThresholds 配置对象
        """
        thresholds_config = config.get("alert_thresholds", {})

        return AlertThresholds(
            dangling_reference_window_seconds=thresholds_config.get(
                "dangling_reference_window_seconds", 1800
            ),
            intraoperative_window_seconds=thresholds_config.get(
                "intraoperative_window_seconds", 1800
            ),
            alert_rate_limit_per_minute=thresholds_config.get(
                "alert_rate_limit_per_minute", 1
            ),
            clock_skew_tolerance_seconds=thresholds_config.get(
                "clock_skew_tolerance_seconds", 300
            ),
        )

    def load_timestamp_preference(self, config: dict) -> AuthoritativeTimestampPreference:
        """加载权威时间戳优先级配置

        Args:
            config: 原始配置字典

        Returns:
            AuthoritativeTimestampPreference 配置对象
        """
        ts_config = config.get("authoritative_timestamp_preference", {})
        preferred_order = ts_config.get(
            "preferred_order", ["device", "his", "manual"]
        )

        return AuthoritativeTimestampPreference(preferred_order=preferred_order)

    def load_report_format(self, config: dict) -> ReportFormatConfig:
        """加载报告格式配置

        Args:
            config: 原始配置字典

        Returns:
            ReportFormatConfig 配置对象
        """
        report_config = config.get("report_format", {})

        return ReportFormatConfig(
            compliance_standard=report_config.get("compliance_standard", "ws445_2010"),
            include_hmac=report_config.get("include_hmac", True),
            include_audit_log=report_config.get("include_audit_log", True),
            html_template=report_config.get("html_template", "report_template.html"),
        )

    def validate_config(self, config: dict) -> list[str]:
        """验证配置完整性

        Args:
            config: 原始配置字典

        Returns:
            错误信息列表（空列表表示验证通过）
        """
        errors = []

        # 验证 priority_rules
        priority_rules = config.get("priority_rules")
        if not priority_rules:
            errors.append("缺少必填字段: priority_rules")
        elif not isinstance(priority_rules, dict):
            errors.append("priority_rules 必须是字典类型")
        else:
            for dept, rule_data in priority_rules.items():
                if "base_weight" not in rule_data:
                    errors.append(f"科室 {dept} 缺少 base_weight 字段")
                if not isinstance(rule_data.get("base_weight"), (int, float)):
                    errors.append(f"科室 {dept} 的 base_weight 必须是数字")

        # 验证 dept_mapping
        dept_mapping = config.get("dept_mapping")
        if dept_mapping is not None:
            if not isinstance(dept_mapping, dict):
                errors.append("dept_mapping 必须是字典类型")
            else:
                for dept_name, mapping_data in dept_mapping.items():
                    if isinstance(mapping_data, dict):
                        if "dept_id" not in mapping_data:
                            errors.append(f"科室 {dept_name} 缺少 dept_id 字段")

        # 验证 alert_thresholds
        alert_thresholds = config.get("alert_thresholds")
        if alert_thresholds is not None:
            if not isinstance(alert_thresholds, dict):
                errors.append("alert_thresholds 必须是字典类型")

        return errors

    def get_config(self) -> Optional[AppConfig]:
        """获取当前加载的配置"""
        return self._config

    def watch_config_changes(
        self,
        config_path: str,
        callback: Callable[[AppConfig], None],
        poll_interval: float = 2.0,
    ) -> threading.Thread:
        """监控配置文件变化并触发热更新

        Args:
            config_path: 配置文件路径
            callback: 配置变化时的回调函数
            poll_interval: 轮询间隔（秒），默认2秒

        Returns:
            监控线程对象
        """
        if self._watcher is not None and self._watcher.is_alive():
            self._watcher.join(timeout=1.0)

        self._watcher_active = True

        def _watcher_loop():
            last_mtime = None
            if os.path.exists(config_path):
                last_mtime = os.path.getmtime(config_path)

            while self._watcher_active:
                try:
                    if os.path.exists(config_path):
                        current_mtime = os.path.getmtime(config_path)
                        if last_mtime is None or current_mtime != last_mtime:
                            last_mtime = current_mtime
                            try:
                                new_config = self.load_yaml_config(config_path)
                                callback(new_config)
                            except Exception as e:
                                print(f"热更新配置失败: {e}")
                except Exception as e:
                    print(f"监控配置文件失败: {e}")

                # 使用短暂睡眠避免高CPU占用
                threading.Event().wait(poll_interval)

        self._watcher = threading.Thread(target=_watcher_loop, daemon=True)
        self._watcher.start()
        return self._watcher

    def stop_watcher(self) -> None:
        """停止配置文件监控"""
        self._watcher_active = False
        if self._watcher is not None:
            self._watcher.join(timeout=3.0)
            self._watcher = None


# 全局默认加载器实例
_default_loader: Optional[ConfigLoader] = None


def get_default_loader() -> ConfigLoader:
    """获取全局默认配置加载器实例"""
    global _default_loader
    if _default_loader is None:
        _default_loader = ConfigLoader()
    return _default_loader


def reload_config(config_path: str) -> AppConfig:
    """快捷函数：重新加载配置文件"""
    loader = get_default_loader()
    return loader.load_yaml_config(config_path)