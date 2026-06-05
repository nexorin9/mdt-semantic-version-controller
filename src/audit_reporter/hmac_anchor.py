"""HMAC 防篡改锚定模块

为 MDT 会诊审计报告提供 HMAC-SHA256 锚定，防止报告被篡改。
"""

import hashlib
import hmac
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional


def compute_hmac(report_content: str, secret_key: str) -> str:
    """计算报告内容的 HMAC-SHA256

    Args:
        report_content: 报告内容（JSON字符串或原始文本）
        secret_key: HMAC 密钥

    Returns:
        HMAC-SHA256 十六进制字符串
    """
    if isinstance(report_content, str):
        report_content = report_content.encode("utf-8")
    key = secret_key.encode("utf-8")
    return hmac.new(key, report_content, hashlib.sha256).hexdigest()


def verify_hmac(report_content: str, hmac_value: str, secret_key: str) -> bool:
    """验证报告完整性

    Args:
        report_content: 报告内容
        hmac_value: 待验证的 HMAC 值
        secret_key: HMAC 密钥

    Returns:
        True 如果验证通过，False 否则
    """
    expected = compute_hmac(report_content, secret_key)
    return hmac.compare_digest(expected, hmac_value)


def anchor_report(report_path: str, secret_key: str) -> str:
    """对报告文件生成 HMAC 锚定，写入同目录 .anchor 文件

    Args:
        report_path: 报告文件路径
        secret_key: HMAC 密钥

    Returns:
        锚定文件路径
    """
    report_path = Path(report_path)
    with open(report_path, "r", encoding="utf-8") as f:
        content = f.read()

    hmac_value = compute_hmac(content, secret_key)
    anchor_path = report_path.with_suffix(report_path.suffix + ".anchor")

    anchor_data = {
        "report_path": str(report_path),
        "hmac": hmac_value,
        "algorithm": "HMAC-SHA256",
        "anchored_at": datetime.now().isoformat(),
        "file_size": os.path.getsize(report_path),
    }

    with open(anchor_path, "w", encoding="utf-8") as f:
        json.dump(anchor_data, f, ensure_ascii=False, indent=2)

    return str(anchor_path)


def verify_report(report_path: str, secret_key: str) -> dict:
    """验证报告是否被篡改

    Args:
        report_path: 报告文件路径
        secret_key: HMAC 密钥

    Returns:
        验证结果字典（is_valid, anchor_path, anchored_at, hmac 等）
    """
    report_path = Path(report_path)
    anchor_path = report_path.with_suffix(report_path.suffix + ".anchor")

    if not anchor_path.exists():
        return {
            "is_valid": False,
            "error": "锚定文件不存在",
            "report_path": str(report_path),
        }

    with open(anchor_path, "r", encoding="utf-8") as f:
        anchor_data = json.load(f)

    with open(report_path, "r", encoding="utf-8") as f:
        content = f.read()

    is_valid = verify_hmac(content, anchor_data["hmac"], secret_key)

    return {
        "is_valid": is_valid,
        "report_path": str(report_path),
        "anchor_path": str(anchor_path),
        "anchored_at": anchor_data.get("anchored_at"),
        "algorithm": anchor_data.get("algorithm"),
        "hmac": anchor_data.get("hmac"),
        "file_size": anchor_data.get("file_size"),
    }


def generate_anchor_certificate(session_id: str, report_path: str) -> dict:
    """生成锚定证书

    Args:
        session_id: MDT 会诊会话 ID
        report_path: 报告文件路径

    Returns:
        锚定证书字典
    """
    report_path = Path(report_path)
    anchor_path = report_path.with_suffix(report_path.suffix + ".anchor")

    certificate = {
        "certificate_id": f"ANCHOR-{session_id}-{int(datetime.now().timestamp())}",
        "session_id": session_id,
        "report_path": str(report_path.resolve()),
        "generated_at": datetime.now().isoformat(),
    }

    if anchor_path.exists():
        with open(anchor_path, "r", encoding="utf-8") as f:
            anchor_data = json.load(f)
        certificate["anchor"] = anchor_data

    return certificate