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
import base64
import http.client
import json
import logging
import os
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union
from urllib.parse import urlsplit

LOGGER = logging.getLogger("food_management.database")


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


def _normalize_turso_pipeline_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    elif not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
    if not url.endswith("/v2/pipeline"):
        url = url + "/v2/pipeline"
    return url


def _encode_hrana_arg(val: Any) -> Dict[str, Any]:
    if val is None:
        return {"type": "null"}
    if isinstance(val, bool):
        return {"type": "integer", "value": "1" if val else "0"}
    if isinstance(val, int):
        return {"type": "integer", "value": str(val)}
    if isinstance(val, float):
        return {"type": "float", "value": val}
    if isinstance(val, (bytes, bytearray)):
        return {"type": "blob", "base64": base64.b64encode(bytes(val)).decode("ascii")}
    return {"type": "text", "value": str(val)}


def _decode_hrana_cell(cell: Dict[str, Any]) -> Any:
    t = cell.get("type")
    if t == "null" or t is None:
        return None
    if t == "integer":
        return int(cell["value"])
    if t == "float":
        return float(cell["value"])
    if t == "blob":
        return base64.b64decode(cell.get("base64", ""))
    return cell.get("value")


def _raise_turso_error(message: str) -> None:
    upper = message.upper()
    if (
        "CONSTRAINT" in upper
        or "UNIQUE" in upper
        or "FOREIGN KEY" in upper
        or "CHECK" in upper
        or "NOT NULL" in upper
    ):
        raise sqlite3.IntegrityError(message)
    raise sqlite3.OperationalError(message)


class _TursoHttpCursor:
    """sqlite3.Cursor-compatible wrapper executing statements over Turso Hrana HTTP v2."""

    def __init__(self, conn: "_TursoHttpConnection") -> None:
        self._conn = conn
        self._rows: List[_DictRow] = []
        self._idx: int = 0
        self.lastrowid: Optional[int] = None
        self.rowcount: int = -1
        self.description: Optional[List[Tuple[str, None, None, None, None, None, None]]] = None

    def execute(self, query: str, params: Any = ()) -> "_TursoHttpCursor":
        result = self._conn._execute_single(query, params)
        cols = [str(c.get("name") or f"col_{i}") for i, c in enumerate(result.get("cols") or [])]
        self.description = [(c, None, None, None, None, None, None) for c in cols] if cols else None
        raw_rows = result.get("rows") or []
        self._rows = [
            _DictRow(cols, tuple(_decode_hrana_cell(cell) for cell in row))
            for row in raw_rows
        ]
        self._idx = 0
        raw_rowid = result.get("last_insert_rowid")
        self.lastrowid = int(raw_rowid) if raw_rowid is not None else None
        affected = result.get("affected_row_count")
        self.rowcount = int(affected) if affected is not None else -1
        return self

    def fetchone(self) -> Optional[_DictRow]:
        if self._idx >= len(self._rows):
            return None
        row = self._rows[self._idx]
        self._idx += 1
        return row

    def fetchall(self) -> List[_DictRow]:
        rest = self._rows[self._idx:]
        self._idx = len(self._rows)
        return rest


class _TursoHttpConnection:
    """Pure-Python Turso Cloud SQLite client using official Hrana HTTP v2 (/v2/pipeline).

    Zero native Rust dependencies — works reliably on Render Free and local Python 3.10+.
    Supports single queries, batched executescript(), and stateful baton transactions.
    """

    is_turso = True

    def __init__(self, sync_url: str, auth_token: str, timeout: float = 12.0) -> None:
        self._pipeline_url = _normalize_turso_pipeline_url(sync_url)
        self._auth_token = auth_token
        self._timeout = timeout
        self._baton: Optional[str] = None
        self._sticky_url: Optional[str] = None
        self._http_conn: Optional[http.client.HTTPConnection] = None
        self._http_origin: Optional[Tuple[str, str, int]] = None
        self._ssl_ctx = ssl.create_default_context()

    def _close_http(self) -> None:
        if self._http_conn is not None:
            try:
                self._http_conn.close()
            except Exception:
                pass
            self._http_conn = None
            self._http_origin = None

    def _get_http_conn(self, target_url: str) -> Tuple[http.client.HTTPConnection, str]:
        parsed = urlsplit(target_url)
        scheme = parsed.scheme.lower() or "https"
        host = parsed.hostname or ""
        port = parsed.port or (443 if scheme == "https" else 80)
        path = parsed.path or "/v2/pipeline"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        origin = (scheme, host, port)
        if self._http_conn is None or self._http_origin != origin:
            self._close_http()
            if scheme == "https":
                self._http_conn = http.client.HTTPSConnection(
                    host, port, timeout=self._timeout, context=self._ssl_ctx
                )
            else:
                self._http_conn = http.client.HTTPConnection(host, port, timeout=self._timeout)
            self._http_origin = origin
        return self._http_conn, path

    def _post_pipeline(
        self,
        requests_list: List[Dict[str, Any]],
        *,
        use_baton: bool = False,
        close_stream: bool = False,
    ) -> List[Dict[str, Any]]:
        reqs = list(requests_list)
        if close_stream:
            reqs.append({"type": "close"})

        body: Dict[str, Any] = {"requests": reqs}
        target_url = self._pipeline_url
        if use_baton and self._baton:
            body["baton"] = self._baton
            if self._sticky_url:
                target_url = self._sticky_url

        encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self._auth_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Connection": "keep-alive",
        }

        payload: Optional[Dict[str, Any]] = None
        last_exc: Optional[Exception] = None
        # Retry once transparently if a keep-alive TLS socket was closed by Turso edge
        max_attempts = 2 if not use_baton else 1
        for attempt in range(max_attempts):
            try:
                conn, path = self._get_http_conn(target_url)
                conn.request("POST", path, body=encoded, headers=headers)
                resp = conn.getresponse()
                raw_resp = resp.read()
                if resp.status >= 400:
                    detail = raw_resp.decode("utf-8", errors="ignore")[:300]
                    self._baton = None
                    self._sticky_url = None
                    if resp.status >= 500:
                        self._close_http()
                    raise sqlite3.OperationalError(f"Turso HTTP {resp.status}: {detail}")
                payload = json.loads(raw_resp.decode("utf-8"))
                break
            except sqlite3.OperationalError:
                raise
            except (http.client.HTTPException, OSError) as exc:
                last_exc = exc
                self._close_http()
                if attempt + 1 < max_attempts:
                    continue
                self._baton = None
                self._sticky_url = None
                raise sqlite3.OperationalError(f"Turso connection error: {exc}") from exc
            except Exception as exc:
                self._close_http()
                self._baton = None
                self._sticky_url = None
                raise sqlite3.OperationalError(f"Turso connection error: {exc}") from exc

        if payload is None:
            raise sqlite3.OperationalError(f"Turso connection error: {last_exc}")

        if close_stream:
            self._baton = None
            self._sticky_url = None
        elif use_baton:
            self._baton = payload.get("baton")
            base_url = payload.get("base_url")
            if base_url:
                self._sticky_url = _normalize_turso_pipeline_url(str(base_url))

        results = payload.get("results") or []
        for item in results:
            if item.get("type") == "error":
                err = item.get("error") or {}
                _raise_turso_error(str(err.get("message") or "Turso SQL execution error"))
        return results

    def _build_stmt(self, query: str, params: Any = ()) -> Dict[str, Any]:
        stmt: Dict[str, Any] = {"sql": query}
        if params:
            stmt["args"] = [_encode_hrana_arg(p) for p in params]
        return {"type": "execute", "stmt": stmt}

    def execute_batch_select(
        self,
        queries: List[Tuple[str, Union[Tuple[Any, ...], List[Any]]]],
    ) -> List[List[Dict[str, Any]]]:
        """Execute multiple SELECT queries in ONE single Turso Hrana HTTP v2 pipeline roundtrip."""
        if not queries:
            return []
        reqs = [self._build_stmt(q, p) for q, p in queries]
        results = self._post_pipeline(reqs, use_baton=False, close_stream=True)
        out: List[List[Dict[str, Any]]] = []
        for idx in range(len(queries)):
            res = results[idx].get("response", {}).get("result", {}) if idx < len(results) else {}
            cols = [str(c.get("name") or f"col_{i}") for i, c in enumerate(res.get("cols") or [])]
            raw_rows = res.get("rows") or []
            out.append(
                [
                    dict(zip(cols, (_decode_hrana_cell(cell) for cell in row)))
                    for row in raw_rows
                ]
            )
        return out

    def _execute_single(self, query: str, params: Any = ()) -> Dict[str, Any]:
        upper = query.strip().upper().rstrip(";")
        if upper in ("BEGIN", "BEGIN TRANSACTION", "BEGIN IMMEDIATE"):
            self._baton = None
            self._sticky_url = None
            results = self._post_pipeline(
                [self._build_stmt("PRAGMA foreign_keys = ON;"), self._build_stmt("BEGIN TRANSACTION;")],
                use_baton=True,
                close_stream=False,
            )
            return results[-1].get("response", {}).get("result", {})

        if upper == "COMMIT":
            if not self._baton:
                return {}
            results = self._post_pipeline(
                [self._build_stmt("COMMIT;")],
                use_baton=True,
                close_stream=True,
            )
            return results[0].get("response", {}).get("result", {})

        if upper == "ROLLBACK":
            if not self._baton:
                return {}
            results = self._post_pipeline(
                [self._build_stmt("ROLLBACK;")],
                use_baton=True,
                close_stream=True,
            )
            return results[0].get("response", {}).get("result", {})

        in_tx = self._baton is not None
        is_read_only = upper.startswith("SELECT") or upper.startswith("WITH ") or upper.startswith("PRAGMA ")
        reqs = [self._build_stmt(query, params)]
        prepend_fk = (not in_tx) and (not is_read_only)
        if prepend_fk:
            reqs = [self._build_stmt("PRAGMA foreign_keys = ON;")] + reqs
        results = self._post_pipeline(reqs, use_baton=in_tx, close_stream=not in_tx)
        idx = 1 if prepend_fk else 0
        return results[idx].get("response", {}).get("result", {})

    def cursor(self) -> _TursoHttpCursor:
        return _TursoHttpCursor(self)

    def execute(self, query: str, params: Any = ()) -> _TursoHttpCursor:
        cur = self.cursor()
        return cur.execute(query, params)

    def executescript(self, script: str) -> None:
        stmts = [
            s for s in _split_sql_statements(script)
            if not s.upper().startswith("PRAGMA JOURNAL_MODE")
            and not s.upper().startswith("PRAGMA SYNCHRONOUS")
        ]
        if not stmts:
            return
        # Send in batches of up to 40 statements per HTTP request for fast startup
        chunk_size = 40
        for i in range(0, len(stmts), chunk_size):
            batch = [self._build_stmt("PRAGMA foreign_keys = ON;")] + [
                self._build_stmt(s) for s in stmts[i:i + chunk_size]
            ]
            self._post_pipeline(batch, use_baton=False, close_stream=True)

    def commit(self) -> None:
        if self._baton:
            self._execute_single("COMMIT;")

    def rollback(self) -> None:
        if self._baton:
            self._execute_single("ROLLBACK;")

    def sync(self) -> None:
        # Turso HTTP v2 writes directly to primary cloud DB; no extra sync needed
        pass

    def close(self) -> None:
        if self._baton:
            try:
                self._post_pipeline([], use_baton=True, close_stream=True)
            except Exception:
                self._baton = None
                self._sticky_url = None
        self._close_http()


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
        # Seed monotonic version with epoch ms so Render restarts never reset version below open clients
        self._db_version: int = int(time.time() * 1000)
        self._initialized = True
        self.configure(db_path=db_path, schema_path=schema_path, seed_path=seed_path)

    def bump_version(self) -> int:
        with self.lock:
            self._db_version += 1
            return self._db_version

    def get_version(self) -> int:
        with self.lock:
            return self._db_version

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
        return bool(url and token and self.db_path != ":memory:")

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
            return _TursoHttpConnection(sync_url=url, auth_token=token)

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
                conn.execute("BEGIN TRANSACTION;")
                yield conn
                conn.execute("COMMIT;")
                if is_turso:
                    self._sync_if_turso(conn)
                self._db_version += 1
            except Exception:
                try:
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
            self._db_version += 1

    def create_snapshot(self, backup_filename: str = "seed_backup.db") -> str:
        """
        Save a thread-safe SQLite snapshot via the native Online Backup API.
        Flushes WAL checkpoint first so the backup file is self-contained.
        """
        safe_name = os.path.basename(backup_filename) or "seed_backup.db"
        backup_path = os.path.join(self.db_dir, safe_name)
        with self.lock:
            if self.is_turso_active:
                # Export live Turso cloud state into a clean local SQLite snapshot file
                snap_conn = sqlite3.connect(backup_path)
                try:
                    snap_conn.execute("PRAGMA foreign_keys = OFF;")
                    if os.path.exists(self.schema_path):
                        with open(self.schema_path, "r", encoding="utf-8") as f:
                            snap_conn.executescript(f.read())
                    turso_conn = self._ensure_conn()
                    for tbl in (
                        "categories",
                        "units",
                        "storage_locations",
                        "foods",
                        "food_items",
                        "inventory_transactions",
                        "system_settings",
                        "recipes",
                    ):
                        snap_conn.execute(f"DELETE FROM {tbl};")
                        rows = [dict(r) for r in turso_conn.execute(f"SELECT * FROM {tbl};").fetchall()]
                        if rows:
                            cols = list(rows[0].keys())
                            placeholders = ", ".join("?" for _ in cols)
                            col_list = ", ".join(cols)
                            snap_conn.executemany(
                                f"INSERT INTO {tbl} ({col_list}) VALUES ({placeholders});",
                                [tuple(r[c] for c in cols) for r in rows],
                            )
                    snap_conn.commit()
                finally:
                    snap_conn.close()
                return backup_path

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
                conn.executescript(
                    "DELETE FROM inventory_transactions;\n"
                    "DELETE FROM food_items;\n"
                    "DELETE FROM foods;\n"
                    "DELETE FROM storage_locations;\n"
                    "DELETE FROM units;\n"
                    "DELETE FROM categories;\n"
                    "DELETE FROM recipes;\n"
                    "DELETE FROM system_settings;\n"
                )
                if os.path.exists(self.seed_path):
                    with open(self.seed_path, "r", encoding="utf-8") as f:
                        conn.executescript(f.read())
                self._db_version += 1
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
            self._db_version += 1

        return {
            "ok": True,
            "success": True,
            "backup_path": backup_path,
            "source": "seed_scripts" if force_from_seed else "snapshot",
        }

    def fetch_batch(
        self,
        queries: List[Tuple[str, Union[Tuple[Any, ...], List[Any]]]],
    ) -> List[List[Dict[str, Any]]]:
        """Execute multiple SELECT queries in one locked batch (1 single HTTP roundtrip on Turso)."""
        if not queries:
            return []
        with self.lock:
            conn = self._ensure_conn()
            if getattr(conn, "is_turso", False) and hasattr(conn, "execute_batch_select"):
                return conn.execute_batch_select(queries)
            results: List[List[Dict[str, Any]]] = []
            for q, p in queries:
                cursor = conn.cursor()
                cursor.execute(q, p)
                results.append([dict(row) for row in cursor.fetchall()])
            return results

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
                self._db_version += 1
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


def query_batch(
    queries: List[Tuple[str, Union[Tuple[Any, ...], List[Any]]]],
) -> List[List[Dict[str, Any]]]:
    """Execute multiple SELECT queries in one single batch (1 HTTP pipeline call on Turso)."""
    return db.fetch_batch(queries)


def get_db_version() -> int:
    """Return monotonic DB mutation version counter for instant multi-client cache coherence."""
    return db.get_version()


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
