"""记忆存储：纯 sqlite3，文件 data/memory.db。

三张表：
- profile(key PK, value, updated_at)
- facts(id PK, subject, attr, value, confidence, active, source, activated_at, updated_at,
       UNIQUE(subject,attr))；source 取 'user'|'answer'，标注事实依据来源
- episodes(id PK, ts, query, scenes, summary, adopted)

模块级 DB_PATH 可被测试 monkeypatch 到临时文件路径；所有函数默认读它。
连接一律用 with 语句自动 close，避免 Windows 下文件句柄占用（WinError 32）。
"""
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "memory.db"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _connect(db_path=None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else Path(DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(str(path))


def init_db(db_path=None) -> None:
    """建表 + 开 WAL。幂等：重复调用不报错。"""
    with _connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS profile (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT,
                attr TEXT,
                value TEXT,
                confidence REAL,
                active INTEGER,
                updated_at TEXT,
                UNIQUE(subject, attr)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS episodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT,
                query TEXT,
                scenes TEXT,
                summary TEXT,
                adopted INTEGER
            )
            """
        )
        # 迁移：旧库 facts 表缺 source / activated_at 列时用 ALTER 补列，不重建表丢数据。
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(facts)").fetchall()}
            if "source" not in cols:
                conn.execute("ALTER TABLE facts ADD COLUMN source TEXT DEFAULT 'user'")
            if "activated_at" not in cols:
                conn.execute("ALTER TABLE facts ADD COLUMN activated_at TEXT")
        except Exception:  # noqa: BLE001 —— 迁移失败不阻断建表主流程
            pass
        conn.commit()


def upsert_profile(key: str, value: str, db_path=None) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO profile(key, value, updated_at) VALUES(?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (key, value, _now()),
        )
        conn.commit()


def upsert_fact(subject: str, attr: str, value: str, confidence: float,
                active: bool, source: str = "user", activated_at: str | None = None,
                db_path=None) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO facts(subject, attr, value, confidence, active, updated_at, source, activated_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(subject, attr) DO UPDATE SET
                value=excluded.value, confidence=excluded.confidence,
                active=excluded.active, updated_at=excluded.updated_at, source=excluded.source,
                activated_at=COALESCE(excluded.activated_at, facts.activated_at)
            """,
            (subject, attr, value, confidence, 1 if active else 0, _now(), source, activated_at),
        )
        conn.commit()


def insert_episode(query: str, scenes: str, summary: str, adopted: bool, db_path=None) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO episodes(ts, query, scenes, summary, adopted) VALUES(?, ?, ?, ?, ?)",
            (_now(), query, scenes, summary, 1 if adopted else 0),
        )
        conn.commit()


def load_profile(db_path=None, limit: int = 8) -> list[tuple[str, str, str]]:
    """最近更新的 limit 条画像，按 updated_at 降序。"""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT key, value, updated_at FROM profile ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [(r[0], r[1] or "", r[2] or "") for r in rows]


def count_profile(db_path=None) -> int:
    """画像总条数（不截断），供 reader 计算「共 N 条」。"""
    init_db(db_path)
    with _connect(db_path) as conn:
        n = conn.execute("SELECT COUNT(*) FROM profile").fetchone()[0]
    return int(n or 0)


def load_active_facts(db_path=None) -> list[tuple]:
    """所有 active=1 的事实，按 updated_at 降序。
    返回 (subject, attr, value, updated_at, source)。"""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT subject, attr, value, updated_at, source FROM facts "
            "WHERE active=1 ORDER BY updated_at DESC"
        ).fetchall()
    return rows


def get_fact(subject: str, attr: str, db_path=None) -> dict | None:
    """按 (subject, attr) 取单条事实完整字段（含 source/active/activated_at），不存在返回 None。
    供 writer 判断是否已有用户来源事实，避免被答案复述降级。"""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT subject, attr, value, confidence, active, source, activated_at, updated_at "
            "FROM facts WHERE subject=? AND attr=?",
            (subject, attr),
        ).fetchone()
    return dict(row) if row else None


def list_active_facts(db_path=None) -> list[dict]:
    """API 用：所有 active=1 的事实，返回完整字段 dict 列表（含 confidence/source/activated_at）。"""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT subject, attr, value, confidence, source, activated_at, updated_at FROM facts "
            "WHERE active=1 ORDER BY updated_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def count_episodes(db_path=None) -> int:
    init_db(db_path)
    with _connect(db_path) as conn:
        n = conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
    return int(n or 0)


def clear_all(db_path=None) -> None:
    """清空三张表（评测每条用例前 / API 演示用）。"""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM profile")
        conn.execute("DELETE FROM facts")
        conn.execute("DELETE FROM episodes")
        conn.commit()
