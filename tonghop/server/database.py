"""
============================================================================
HỆ THỐNG QUẢN LÝ THỰC PHẨM GIA ĐÌNH - MÔN HỌC LẬP TRÌNH MẠNG
Server Database Connection & Transaction Layer (SQLite WAL + RLock)
File: server/database.py
============================================================================
Strictly owns ONLY SQLite connections, WAL mode, PRAGMA foreign_keys,
thread-safe RLock synchronization, and transaction primitives.
No HTTP/TCP networking and no domain business logic live here.
"""

from __future__ import annotations

import atexit
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union

LOGGER = logging.getLogger("food_management.database")

_libsql: Any = None
for _mod_name in ("libsql", "libsql_experimental"):
    try:
        _libsql = __import__(_mod_name)
        break
    except Exception:
        continue


class _DictRow(dict):
    """Row adapter compatible with sqlite3.Row: supports row['col'], dict(row), and row[0]."""

    def __init__(self, columns: List[str], values: Tuple[Any, ...]) -> None:
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _split_sql_statements(script: str) -> List[str]:
    """Split a multi-statement SQLite script safely using sqlite3.complete_statement."""
    statements: List[str] = []
    buffer: List[str] = []
    for line in script.splitlines(keepends=True):
        stripped = line.strip()
        if not buffer and (not stripped or stripped.startswith("--")):
            continue
        buffer.append(line)
        candidate = "".join(buffer)
        if sqlite3.complete_statement(candidate):
            cleaned = candidate.strip()
            if cleaned and not cleaned.startswith("--"):
                statements.append(cleaned)
            buffer = []
    trailing = "".join(buffer).strip()
    if trailing and not trailing.startswith("--"):
        statements.append(trailing)
    return statements


class _LibsqlCompatCursor:
    """Wraps a libSQL cursor so fetchone()/fetchall() return sqlite3.Row-compatible dicts."""

    def __init__(self, raw_cursor: Any) -> None:
        self._cur = raw_cursor

    def _columns(self) -> List[str]:
        desc = getattr(self._cur, "description", None) or ()
        return [str(col[0]) for col in desc]

    def _wrap_row(self, row: Any) -> Optional[_DictRow]:
        if row is None:
            return None
        if isinstance(row, _DictRow):
            return row
        return _DictRow(self._columns(), tuple(row))

    def execute(self, query: str, params: Any = ()) -> "_LibsqlCompatCursor":
        if params:
            self._cur.execute(query, tuple(params))
        else:
            self._cur.execute(query)
        return self

    def fetchone(self) -> Optional[_DictRow]:
        return self._wrap_row(self._cur.fetchone())

    def fetchall(self) -> List[_DictRow]:
        rows = self._cur.fetchall() or []
        cols = self._columns()
        return [_DictRow(cols, tuple(r)) for r in rows]

    @property
    def lastrowid(self) -> Any:
        return getattr(self._cur, "lastrowid", None)

    @property
    def rowcount(self) -> int:
        return int(getattr(self._cur, "rowcount", -1))

    @property
    def description(self) -> Any:
        return getattr(self._cur, "description", None)


class _LibsqlCompatConnection:
    """Wraps a Turso libSQL Embedded Replica connection with sqlite3-compatible API."""

    is_turso = True

    def __init__(self, raw_conn: Any) -> None:
        self._conn = raw_conn

    def cursor(self) -> _LibsqlCompatCursor:
        return _LibsqlCompatCursor(self._conn.cursor())

    def execute(self, query: str, params: Any = ()) -> _LibsqlCompatCursor:
        cur = self.cursor()
        return cur.execute(query, params)

    def executescript(self, script: str) -> None:
        for stmt in _split_sql_statements(script):
            self._conn.execute(stmt)
        self.commit()

    def commit(self) -> None:
        if hasattr(self._conn, "commit"):
            self._conn.commit()

    def rollback(self) -> None:
        if hasattr(self._conn, "rollback"):
            self._conn.rollback()

    def sync(self) -> None:
        if hasattr(self._conn, "sync"):
            self._conn.sync()

    def close(self) -> None:
        if hasattr(self._conn, "close"):
            self._conn.close()


def _turso_credentials() -> Tuple[str, str]:
    if os.environ.get("FEFO_DISABLE_TURSO") == "1":
        return "", ""
    url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    return url, token


def _default_paths() -> Tuple[str, str, str]:
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    db_dir = os.path.join(base_dir, "database")
    return (
        os.environ.get("FEFO_DB_PATH") or os.path.join(db_dir, "food_management.db"),
        os.environ.get("FEFO_SCHEMA_PATH") or os.path.join(db_dir, "schema.sql"),
        os.environ.get("FEFO_SEED_PATH") or os.path.join(db_dir, "seed_data.sql"),
    )


class DatabaseManager:
    """Thread-safe SQLite connection & transaction manager (WAL + FK ON)."""

    _instance: Optional["DatabaseManager"] = None
    _init_lock = threading.Lock()

    def __new__(cls, *args: Any, **kwargs: Any) -> "DatabaseManager":
        with cls._init_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
            return cls._instance

    def __init__(
        self,
        db_path: Optional[str] = None,
        schema_path: Optional[str] = None,
        seed_path: Optional[str] = None,
    ) -> None:
        if getattr(self, "_initialized", False):
            return
        self.lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self._initialized = True
        self.configure(db_path=db_path, schema_path=schema_path, seed_path=seed_path)

    def close(self) -> None:
        """Close the persistent SQLite connection cleanly (safe to call multiple times)."""
        with self.lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def configure(
        self,
        db_path: Optional[str] = None,
        schema_path: Optional[str] = None,
        seed_path: Optional[str] = None,
    ) -> None:
        """Point the manager to a SQLite database file and initialize schema/seed."""
        default_db, default_schema, default_seed = _default_paths()

        with self.lock:
            self.close()
            if db_path is None:
                self.db_path = default_db
                self.db_dir = os.path.dirname(self.db_path)
                self.schema_path = schema_path or default_schema
                self.seed_path = seed_path or default_seed
            else:
                self.db_path = os.path.abspath(db_path)
                self.db_dir = os.path.dirname(self.db_path)
                local_schema = os.path.join(self.db_dir, "schema.sql")
                local_seed = os.path.join(self.db_dir, "seed_data.sql")
                self.schema_path = schema_path or (local_schema if os.path.exists(local_schema) else default_schema)
                self.seed_path = seed_path or (local_seed if os.path.exists(local_seed) else default_seed)

            os.makedirs(self.db_dir, exist_ok=True)
            self.init_database()

    @property
    def is_turso_active(self) -> bool:
        url, token = _turso_credentials()
        return bool(url and token and _libsql is not None and self.db_path != ":memory:")

    @property
    def db_backend(self) -> str:
        return "turso_libsql" if self.is_turso_active else "sqlite3_local"

    def _sync_if_turso(self, conn: Any) -> None:
        if getattr(conn, "is_turso", False):
            try:
                conn.sync()
            except Exception as exc:
                LOGGER.warning("Turso Cloud sync warning: %s", exc)

    def _open_new_connection(self) -> Any:
        url, token = _turso_credentials()
        if url and token and self.db_path != ":memory:":
            if _libsql is not None:
                raw = _libsql.connect(
                    database=self.db_path,
                    sync_url=url,
                    auth_token=token,
                )
                compat = _LibsqlCompatConnection(raw)
                compat.sync()
                try:
                    compat.execute("PRAGMA foreign_keys = ON;")
                except Exception:
                    pass
                return compat
            LOGGER.warning(
                "TURSO_DATABASE_URL is configured but 'libsql' package is not installed; falling back to local sqlite3."
            )

        conn = sqlite3.connect(
            self.db_path,
            timeout=30.0,
            check_same_thread=False,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 30000;")
        return conn

    def _ensure_conn(self) -> Any:
        if self._conn is None:
            self._conn = self._open_new_connection()
        return self._conn

    def get_connection(self) -> Any:
        """Create a fresh configured SQLite/Turso connection (caller owns closing it)."""
        return self._open_new_connection()

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        """Yield the locked persistent connection inside an atomic BEGIN/COMMIT/ROLLBACK block."""
        with self.lock:
            conn = self._ensure_conn()
            is_turso = getattr(conn, "is_turso", False)
            try:
                if not is_turso:
                    conn.execute("BEGIN TRANSACTION;")
                yield conn
                if is_turso:
                    conn.commit()
                    self._sync_if_turso(conn)
                else:
                    conn.execute("COMMIT;")
            except Exception:
                try:
                    if is_turso:
                        conn.rollback()
                    else:
                        conn.execute("ROLLBACK;")
                except Exception:
                    self.close()
                raise

    def init_database(self, force_seed: bool = False) -> None:
        """Apply schema.sql and seed_data.sql (when database has no categories or forced)."""
        with self.lock:
            conn = self._ensure_conn()
            is_turso = getattr(conn, "is_turso", False)
            if not is_turso:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = NORMAL;")
            if os.path.exists(self.schema_path):
                with open(self.schema_path, "r", encoding="utf-8") as f:
                    conn.executescript(f.read())

            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) AS cnt FROM categories;")
            row = cursor.fetchone()
            has_data = bool(row and row["cnt"] > 0)

            if (not has_data or force_seed) and os.path.exists(self.seed_path):
                with open(self.seed_path, "r", encoding="utf-8") as f:
                    conn.executescript(f.read())

            if is_turso:
                self._sync_if_turso(conn)

    def create_snapshot(self, backup_filename: str = "seed_backup.db") -> str:
        """
        Save a thread-safe SQLite snapshot via the native Online Backup API.
        Flushes WAL checkpoint (or Turso sync) first so the backup file is self-contained.
        """
        safe_name = os.path.basename(backup_filename) or "seed_backup.db"
        backup_path = os.path.join(self.db_dir, safe_name)
        with self.lock:
            if self.is_turso_active:
                self._sync_if_turso(self._ensure_conn())
                source_conn = sqlite3.connect(self.db_path)
            else:
                source_conn = self.get_connection()
            try:
                source_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                dest_conn = sqlite3.connect(backup_path)
                try:
                    source_conn.backup(dest_conn)
                finally:
                    dest_conn.close()
            finally:
                source_conn.close()
        return backup_path

    def quick_reset(self, backup_filename: str = "seed_backup.db", force_from_seed: bool = False) -> Dict[str, Any]:
        """
        1-click atomic database restore (Quick Reset).
        Uses SQLite Online Backup API locally, or clean SQL re-seed + sync on Turso Cloud.
        """
        safe_name = os.path.basename(backup_filename) or "seed_backup.db"
        backup_path = os.path.join(self.db_dir, safe_name)
        with self.lock:
            if self.is_turso_active:
                conn = self._ensure_conn()
                for tbl in (
                    "inventory_transactions",
                    "food_items",
                    "foods",
                    "storage_locations",
                    "units",
                    "categories",
                    "recipes",
                    "system_settings",
                ):
                    conn.execute(f"DELETE FROM {tbl};")
                conn.commit()
                if os.path.exists(self.seed_path):
                    with open(self.seed_path, "r", encoding="utf-8") as f:
                        conn.executescript(f.read())
                self._sync_if_turso(conn)
                return {
                    "ok": True,
                    "success": True,
                    "backup_path": backup_path,
                    "source": "turso_seed_scripts",
                }

            if force_from_seed or not os.path.exists(backup_path):
                seed_mem = sqlite3.connect(":memory:")
                try:
                    seed_mem.execute("PRAGMA foreign_keys = ON;")
                    if os.path.exists(self.schema_path):
                        with open(self.schema_path, "r", encoding="utf-8") as f:
                            seed_mem.executescript(f.read())
                    if os.path.exists(self.seed_path):
                        with open(self.seed_path, "r", encoding="utf-8") as f:
                            seed_mem.executescript(f.read())
                    snap_conn = sqlite3.connect(backup_path)
                    try:
                        seed_mem.backup(snap_conn)
                    finally:
                        snap_conn.close()
                finally:
                    seed_mem.close()

            dest_conn = self._ensure_conn()
            src_conn = sqlite3.connect(backup_path)
            try:
                src_conn.backup(dest_conn)
            finally:
                src_conn.close()
            dest_conn.execute("PRAGMA foreign_keys = ON;")
            dest_conn.execute("PRAGMA journal_mode = WAL;")
            dest_conn.execute("PRAGMA synchronous = NORMAL;")
            dest_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

        return {
            "ok": True,
            "success": True,
            "backup_path": backup_path,
            "source": "seed_scripts" if force_from_seed else "snapshot",
        }

    def fetch_all(self, query: str, params: Union[Tuple[Any, ...], List[Any]] = ()) -> List[Dict[str, Any]]:
        with self.lock:
            conn = self._ensure_conn()
            cursor = conn.cursor()
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def fetch_one(self, query: str, params: Union[Tuple[Any, ...], List[Any]] = ()) -> Optional[Dict[str, Any]]:
        with self.lock:
            conn = self._ensure_conn()
            cursor = conn.cursor()
            cursor.execute(query, params)
            row = cursor.fetchone()
            return dict(row) if row else None

    def execute_non_query(
        self,
        query: str,
        params: Union[Tuple[Any, ...], List[Any]] = (),
    ) -> Dict[str, Any]:
        with self.lock:
            conn = self._ensure_conn()
            is_turso = getattr(conn, "is_turso", False)
            try:
                cursor = conn.cursor()
                if not is_turso:
                    cursor.execute("BEGIN TRANSACTION;")
                cursor.execute(query, params)
                lastrowid = cursor.lastrowid
                rowcount = cursor.rowcount
                if is_turso:
                    conn.commit()
                    self._sync_if_turso(conn)
                else:
                    cursor.execute("COMMIT;")
                return {"lastrowid": lastrowid, "rows_affected": rowcount}
            except Exception:
                try:
                    if is_turso:
                        conn.rollback()
                    else:
                        conn.execute("ROLLBACK;")
                except Exception:
                    self.close()
                raise


db = DatabaseManager()
atexit.register(db.close)


def get_connection() -> sqlite3.Connection:
    """Return a configured SQLite connection from the active DatabaseManager."""
    return db.get_connection()


@contextmanager
def DatabaseTransaction() -> Iterator[sqlite3.Connection]:
    """Context manager wrapping an atomic SQLite transaction under RLock."""
    with db.transaction() as conn:
        yield conn


def query_all(query: str, params: Union[Tuple[Any, ...], List[Any]] = ()) -> List[Dict[str, Any]]:
    """Execute a SELECT query and return all rows as dictionaries."""
    return db.fetch_all(query, params)


def query_one(query: str, params: Union[Tuple[Any, ...], List[Any]] = ()) -> Optional[Dict[str, Any]]:
    """Execute a SELECT query and return the first row as a dict, or None."""
    return db.fetch_one(query, params)


def execute_mutation(
    query: str,
    params: Union[Tuple[Any, ...], List[Any]] = (),
) -> Dict[str, Any]:
    """Execute an INSERT/UPDATE/DELETE mutation inside a locked transaction."""
    return db.execute_non_query(query, params)


def init_database(force_seed: bool = False) -> None:
    """Initialize or re-seed the active SQLite database."""
    db.init_database(force_seed=force_seed)


def create_snapshot(backup_filename: str = "seed_backup.db") -> str:
    """Create a thread-safe SQLite snapshot of the active database."""
    return db.create_snapshot(backup_filename=backup_filename)


def quick_reset(backup_filename: str = "seed_backup.db", force_from_seed: bool = False) -> Dict[str, Any]:
    """Restore the active SQLite database from snapshot or clean seed scripts."""
    return db.quick_reset(backup_filename=backup_filename, force_from_seed=force_from_seed)


def get_db_backend() -> str:
    """Return active storage backend ('turso_libsql' or 'sqlite3_local')."""
    return db.db_backend


def run_self_test() -> None:
    """Quick CLI self-check for SQLite WAL connection and schema integrity."""
    print("=" * 70)
    print("▶ KIỂM THỬ TẦNG KẾT NỐI SQLITE (WAL + FOREIGN KEYS)")
    print(f"  File CSDL: {db.db_path}")
    print("=" * 70)

    fk_row = query_one("PRAGMA foreign_keys;")
    jm_row = query_one("PRAGMA journal_mode;")
    tables = query_all("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
    print(f"✔ PRAGMA foreign_keys = {fk_row}")
    print(f"✔ PRAGMA journal_mode = {jm_row}")
    print(f"✔ Số bảng hiện có: {len(tables)} -> {[t['name'] for t in tables]}")
    print("=" * 70)


if __name__ == "__main__":
    run_self_test()
