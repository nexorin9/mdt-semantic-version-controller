"""Event Bus for MDT Semantic Version Controller

支持告警推送至医务部，支持Webhook/文件/日志三种模式。
"""

import json
import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Callable, Optional

from .detector import DanglingEvent
from .notifier import format_alert_json

# 标准日志记录器
logger = logging.getLogger(__name__)


# ============== Alert Rate Limiter ==============

class AlertRateLimiter:
    """告警频率限制器

    防止同一会话频繁告警（1分钟内最多1条）。
    """

    def __init__(self, window_seconds: int = 60):
        """初始化频率限制器

        Args:
            window_seconds: 时间窗口（秒），默认60秒
        """
        self.window_seconds = window_seconds
        self._last_alert_time: dict[str, float] = {}  # session_id -> 上次告警时间
        self._lock = Lock()

    def can_send(self, session_id: str) -> bool:
        """检查是否可以发送告警

        Args:
            session_id: 会话ID

        Returns:
            True 如果可以发送，False 如果在冷却期内
        """
        with self._lock:
            current_time = time.time()
            last_time = self._last_alert_time.get(session_id, 0)

            if current_time - last_time < self.window_seconds:
                return False

            self._last_alert_time[session_id] = current_time
            return True

    def get_remaining_cooldown(self, session_id: str) -> float:
        """获取剩余冷却时间

        Args:
            session_id: 会话ID

        Returns:
            剩余冷却时间（秒），0 表示可以发送
        """
        with self._lock:
            current_time = time.time()
            last_time = self._last_alert_time.get(session_id, 0)
            elapsed = current_time - last_time
            remaining = self.window_seconds - elapsed

            return max(0, remaining)


# ============== Handler Interfaces ==============

class AlertHandler(ABC):
    """告警处理器抽象基类"""

    @abstractmethod
    def handle(self, dangling_event: DanglingEvent, alert_json: dict) -> bool:
        """处理告警

        Args:
            dangling_event: 悬空引用事件
            alert_json: 格式化的告警JSON

        Returns:
            True 如果处理成功，False 否则
        """
        pass

    @abstractmethod
    def get_handler_type(self) -> str:
        """获取处理器类型名称"""
        pass


# ============== Webhook Handler ==============

class WebhookHandler(AlertHandler):
    """Webhook告警处理器

    POST告警至指定URL（支持配置）。
    """

    def __init__(self, webhook_url: str, timeout: float = 5.0, headers: Optional[dict] = None):
        """初始化Webhook处理器

        Args:
            webhook_url: Webhook URL
            timeout: 请求超时时间（秒）
            headers: 额外的HTTP头
        """
        self.webhook_url = webhook_url
        self.timeout = timeout
        self.headers = headers or {}
        self._logger = logging.getLogger(f"{__name__}.WebhookHandler")

    def get_handler_type(self) -> str:
        return "webhook"

    def handle(self, dangling_event: DanglingEvent, alert_json: dict) -> bool:
        """通过Webhook发送告警

        Args:
            dangling_event: 悬空引用事件
            alert_json: 格式化的告警JSON

        Returns:
            True 如果发送成功，False 否则
        """
        try:
            import urllib.request
            import urllib.error

            # 构建请求数据
            payload = json.dumps(alert_json).encode("utf-8")

            # 构建请求头
            request_headers = {
                "Content-Type": "application/json",
                "User-Agent": "MDT-Semantic-Version-Controller/1.0",
            }
            request_headers.update(self.headers)

            # 发送请求
            req = urllib.request.Request(
                self.webhook_url,
                data=payload,
                headers=request_headers,
                method="POST"
            )

            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                if response.status == 200 or response.status == 201:
                    self._logger.info(
                        f"Webhook告警发送成功: session={dangling_event.session_id}, "
                        f"url={self.webhook_url}"
                    )
                    return True
                else:
                    self._logger.warning(
                        f"Webhook返回异常状态码: {response.status}"
                    )
                    return False

        except urllib.error.URLError as e:
            self._logger.error(f"Webhook请求失败: {e}")
            return False
        except Exception as e:
            self._logger.error(f"Webhook处理异常: {e}")
            return False


# ============== File Handler ==============

class FileHandler(AlertHandler):
    """文件告警处理器

    将告警写入指定日志文件（JSONL格式）。
    """

    def __init__(self, log_file_path: str, append: bool = True):
        """初始化文件处理器

        Args:
            log_file_path: 日志文件路径
            append: 是否追加模式（True追加，False覆盖）
        """
        self.log_file_path = Path(log_file_path)
        self.append = append
        self._lock = Lock()
        self._logger = logging.getLogger(f"{__name__}.FileHandler")

        # 确保目录存在
        self.log_file_path.parent.mkdir(parents=True, exist_ok=True)

    def get_handler_type(self) -> str:
        return "file"

    def handle(self, dangling_event: DanglingEvent, alert_json: dict) -> bool:
        """将告警写入文件

        Args:
            dangling_event: 悬空引用事件
            alert_json: 格式化的告警JSON

        Returns:
            True 如果写入成功，False 否则
        """
        try:
            with self._lock:
                mode = "a" if self.append else "w"
                with open(self.log_file_path, mode, encoding="utf-8") as f:
                    # JSONL格式：每行一个JSON对象
                    f.write(json.dumps(alert_json, ensure_ascii=False) + "\n")

            self._logger.info(
                f"文件告警写入成功: session={dangling_event.session_id}, "
                f"file={self.log_file_path}"
            )
            return True

        except Exception as e:
            self._logger.error(f"文件写入失败: {e}")
            return False


# ============== Log Handler ==============

class LogHandler(AlertHandler):
    """日志告警处理器

    输出到标准日志（可用于Docker环境）。
    """

    def __init__(self, logger_name: Optional[str] = None, level: int = logging.WARNING):
        """初始化日志处理器

        Args:
            logger_name: 日志记录器名称，None使用默认记录器
            level: 日志级别
        """
        self.logger_name = logger_name
        self.level = level
        self._logger = logging.getLogger(logger_name or __name__)
        self._logger.setLevel(level)

    def get_handler_type(self) -> str:
        return "log"

    def handle(self, dangling_event: DanglingEvent, alert_json: dict) -> bool:
        """输出告警到日志

        Args:
            dangling_event: 悬空引用事件
            alert_json: 格式化的告警JSON

        Returns:
            True（日志总是成功）
        """
        # 构建日志消息
        severity = alert_json.get("severity_level", "warning")
        session_id = dangling_event.session_id
        field = dangling_event.field

        log_message = (
            f"[MDT悬空引用告警] session={session_id} field={field} "
            f"severity={severity} old_version={dangling_event.old_version.version_id} "
            f"new_version={dangling_event.new_version.version_id}"
        )

        # 根据严重程度选择日志级别
        if severity == "critical":
            self._logger.error(log_message)
        elif severity == "warning":
            self._logger.warning(log_message)
        else:
            self._logger.info(log_message)

        # 同时记录完整JSON（debug级别）
        self._logger.debug(f"告警详情: {json.dumps(alert_json, ensure_ascii=False)}")

        return True


# ============== Event Bus ==============

class EventBus:
    """事件总线

    支持注册处理器、发送告警、根据配置路由告警。
    """

    def __init__(self):
        """初始化事件总线"""
        self._handlers: dict[str, list[AlertHandler]] = {}  # event_type -> handlers
        self._handler_instances: list[AlertHandler] = []
        self._rate_limiter = AlertRateLimiter(window_seconds=60)
        self._lock = Lock()
        self._logger = logging.getLogger(f"{__name__}.EventBus")

        # 支持的事件类型
        self._event_types = {"dangling_reference", "version_conflict", "priority_arbitration"}

    def register_handler(
        self,
        handler: AlertHandler,
        event_type: Optional[str] = None
    ) -> None:
        """注册告警处理器

        Args:
            handler: 告警处理器实例
            event_type: 事件类型，None表示处理所有类型
        """
        with self._lock:
            if event_type is None:
                # 注册为全局处理器
                self._handler_instances.append(handler)
                self._logger.info(f"注册全局处理器: {handler.get_handler_type()}")
            else:
                # 注册为特定事件类型处理器
                if event_type not in self._event_types:
                    self._event_types.add(event_type)

                if event_type not in self._handlers:
                    self._handlers[event_type] = []

                self._handlers[event_type].append(handler)
                self._logger.info(
                    f"注册处理器到事件类型 {event_type}: {handler.get_handler_type()}"
                )

    def emit(self, dangling_event: DanglingEvent, event_type: str = "dangling_reference") -> bool:
        """发送悬空引用告警

        Args:
            dangling_event: 悬空引用事件
            event_type: 事件类型

        Returns:
            True 如果至少有一个处理器成功，False 如果全部失败
        """
        # 检查频率限制
        if not self._rate_limiter.can_send(dangling_event.session_id):
            remaining = self._rate_limiter.get_remaining_cooldown(dangling_event.session_id)
            self._logger.info(
                f"告警被频率限制拦截: session={dangling_event.session_id}, "
                f"剩余冷却时间={remaining:.1f}秒"
            )
            return False

        # 格式化告警JSON
        alert_json = format_alert_json(dangling_event)

        # 获取处理器列表
        handlers: list[AlertHandler] = []
        with self._lock:
            # 先加特定事件类型处理器
            if event_type in self._handlers:
                handlers.extend(self._handlers[event_type])
            # 再加全局处理器
            handlers.extend(self._handler_instances)

        if not handlers:
            self._logger.warning(f"无注册的处理器处理事件: {event_type}")
            return False

        # 发送给所有处理器
        success_count = 0
        for handler in handlers:
            try:
                if handler.handle(dangling_event, alert_json):
                    success_count += 1
            except Exception as e:
                self._logger.error(
                    f"处理器执行异常: type={handler.get_handler_type()}, error={e}"
                )

        if success_count > 0:
            self._logger.info(
                f"告警发送完成: session={dangling_event.session_id}, "
                f"成功处理器数={success_count}/{len(handlers)}"
            )
            return True
        else:
            self._logger.warning(
                f"所有处理器均失败: session={dangling_event.session_id}"
            )
            return False

    def get_event_types(self) -> list[str]:
        """获取所有已注册的事件类型"""
        with self._lock:
            return list(self._event_types)

    def get_registered_handlers(self) -> dict[str, list[str]]:
        """获取所有已注册的处理器

        Returns:
            字典，key为事件类型，value为处理器类型列表
        """
        with self._lock:
            result = {}
            for event_type, handlers in self._handlers.items():
                result[event_type] = [h.get_handler_type() for h in handlers]
            result["_global"] = [h.get_handler_type() for h in self._handler_instances]
            return result


# ============== Route Alert ==============

def route_alert(
    dangling_event: DanglingEvent,
    config: dict,
    event_bus: Optional[EventBus] = None
) -> bool:
    """根据配置选择推送方式发送告警

    Args:
        dangling_event: 悬空引用事件
        config: 配置字典，包含 alert_handlers 等配置
        event_bus: 可选的事件总线实例

    Returns:
        True 如果发送成功，False 如果全部失败
    """
    if event_bus is None:
        event_bus = EventBus()

    # 获取告警处理器配置
    alert_config = config.get("alert_handlers", {})

    # Webhook配置
    webhook_config = alert_config.get("webhook", {})
    if webhook_config.get("enabled", False):
        webhook_url = webhook_config.get("url", "")
        if webhook_url:
            handler = WebhookHandler(
                webhook_url=webhook_url,
                timeout=webhook_config.get("timeout", 5.0),
                headers=webhook_config.get("headers", {})
            )
            event_bus.register_handler(handler, "dangling_reference")

    # 文件配置
    file_config = alert_config.get("file", {})
    if file_config.get("enabled", False):
        log_file_path = file_config.get("log_file", "logs/alerts.jsonl")
        handler = FileHandler(log_file_path=log_file_path)
        event_bus.register_handler(handler, "dangling_reference")

    # 日志配置（默认启用）
    log_config = alert_config.get("log", {})
    if log_config.get("enabled", True):
        handler = LogHandler(
            logger_name=log_config.get("logger_name"),
            level=getattr(logging, log_config.get("level", "WARNING"), logging.WARNING)
        )
        event_bus.register_handler(handler, "dangling_reference")

    # 发送告警
    return event_bus.emit(dangling_event, "dangling_reference")


# ============== Global Event Bus Instance ==============

_global_event_bus: Optional[EventBus] = None


def get_global_event_bus() -> EventBus:
    """获取全局事件总线单例

    Returns:
        全局事件总线实例
    """
    global _global_event_bus
    if _global_event_bus is None:
        _global_event_bus = EventBus()
    return _global_event_bus


def reset_global_event_bus() -> None:
    """重置全局事件总线（用于测试）"""
    global _global_event_bus
    _global_event_bus = None