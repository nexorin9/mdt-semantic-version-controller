"""SQLite持久化层 for MDT Semantic Version Controller"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from .models import OpinionVersion, ReferencedDecision

# 默认数据库路径（可通过环境变量覆盖）
_DB_PATH = "./data/mdtvc.db"


def set_db_path(path: str) -> None:
    """设置数据库路径"""
    global _DB_PATH
    _DB_PATH = path


def get_db_path() -> str:
    """获取当前数据库路径"""
    return _DB_PATH


@contextmanager
def _get_conn():
    """获取数据库连接的上下文管理器"""
    Path(_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """创建 versions、references、sessions 三张表"""
    with _get_conn() as conn:
        cur = conn.cursor()

        # versions 表：存储意见版本
        cur.execute("""
            CREATE TABLE IF NOT EXISTS versions (
                version_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                field TEXT NOT NULL,
                author_dept TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                opinion_text TEXT NOT NULL,
                parent_version_id TEXT,
                priority_weight REAL NOT NULL,
                referenced_by TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)

        # version_references 表：存储决策对版本的引用（references为SQL保留字）
        cur.execute("""
            CREATE TABLE IF NOT EXISTS version_references (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                version_id TEXT NOT NULL,
                dept TEXT NOT NULL,
                decision TEXT NOT NULL,
                ref_timestamp TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (version_id) REFERENCES versions(version_id)
            )
        """)

        # sessions 表：存储会话元数据
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
        """)

        # 索引：加速按会话/字段查询
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_versions_session_field
            ON versions(session_id, field)
        """)
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_version_references_version
            ON version_references(version_id)
        """)

        conn.commit()


def save_version(version: OpinionVersion, session_id: str) -> None:
    """写入版本记录"""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT OR REPLACE INTO versions
            (version_id, session_id, field, author_dept, timestamp,
             opinion_text, parent_version_id, priority_weight, referenced_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version.version_id,
                session_id,
                version.field,
                version.author_dept,
                version.timestamp.isoformat(),
                version.opinion_text,
                version.parent_version_id,
                version.priority_weight,
                json.dumps(version.referenced_by),
            ),
        )

        # 确保 session 记录存在
        cur.execute(
            """
            INSERT OR IGNORE INTO sessions (session_id)
            VALUES (?)
            """,
            (session_id,),
        )
        cur.execute(
            """
            UPDATE sessions SET updated_at = datetime('now')
            WHERE session_id = ?
            """,
            (session_id,),
        )

        conn.commit()


def save_reference(reference: ReferencedDecision, version_id: str) -> None:
    """写入引用记录"""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO version_references (version_id, dept, decision, ref_timestamp)
            VALUES (?, ?, ?, ?)
            """,
            (
                version_id,
                reference.dept,
                reference.decision,
                reference.ref_timestamp.isoformat(),
            ),
        )
        conn.commit()

        # 更新 versions 表的 referenced_by 列表
        cur.execute(
            "SELECT referenced_by FROM versions WHERE version_id = ?",
            (version_id,),
        )
        row = cur.fetchone()
        if row:
            ref_list = json.loads(row["referenced_by"])
            # 根据 dept + decision 构造一个唯一决策ID
            decision_id = f"{reference.dept}:{reference.decision[:20]}"
            if decision_id not in ref_list:
                ref_list.append(decision_id)
            cur.execute(
                "UPDATE versions SET referenced_by = ? WHERE version_id = ?",
                (json.dumps(ref_list), version_id),
            )
            conn.commit()


def load_versions(session_id: str, field: str) -> list[OpinionVersion]:
    """加载某字段所有版本"""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT * FROM versions
            WHERE session_id = ? AND field = ?
            ORDER BY timestamp ASC
            """,
            (session_id, field),
        )
        rows = cur.fetchall()
        return [_row_to_version(row) for row in rows]


def load_references(version_id: str) -> list[ReferencedDecision]:
    """加载某版本的所有引用"""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT * FROM version_references
            WHERE version_id = ?
            ORDER BY ref_timestamp ASC
            """,
            (version_id,),
        )
        rows = cur.fetchall()
        return [_row_to_reference(row) for row in rows]


def load_session(session_id: str) -> dict[str, list[OpinionVersion]]:
    """加载某会话所有版本（按字段分组）"""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT * FROM versions
            WHERE session_id = ?
            ORDER BY field, timestamp ASC
            """,
            (session_id,),
        )
        rows = cur.fetchall()
        result: dict[str, list[OpinionVersion]] = {}
        for row in rows:
            version = _row_to_version(row)
            if version.field not in result:
                result[version.field] = []
            result[version.field].append(version)
        return result


def append_only_log(action: str, details: dict) -> None:
    """写入 append-only 操作日志（审计用）"""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                details TEXT NOT NULL,
                logged_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        cur.execute(
            "INSERT INTO audit_log (action, details) VALUES (?, ?)",
            (action, json.dumps(details, ensure_ascii=False)),
        )
        conn.commit()


# ------------------------------------------------------------------
# 内部辅助函数
# ------------------------------------------------------------------

def _row_to_version(row: sqlite3.Row) -> OpinionVersion:
    """将数据库行转换为 OpinionVersion 对象"""
    return OpinionVersion(
        version_id=row["version_id"],
        field=row["field"],
        author_dept=row["author_dept"],
        timestamp=datetime.fromisoformat(row["timestamp"]),
        opinion_text=row["opinion_text"],
        parent_version_id=row["parent_version_id"],
        priority_weight=row["priority_weight"],
        referenced_by=json.loads(row["referenced_by"]),
    )


def _row_to_reference(row: sqlite3.Row) -> ReferencedDecision:
    """将数据库行转换为 ReferencedDecision 对象"""
    return ReferencedDecision(
        dept=row["dept"],
        decision=row["decision"],
        ref_version_id=row["version_id"],
        ref_timestamp=datetime.fromisoformat(row["ref_timestamp"]),
    )
