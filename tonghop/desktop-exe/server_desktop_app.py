"""Native Windows Desktop Server Control Application (FEFO-Server).

Pure Python TCP Socket Architecture (Zero HTTP / Zero Port 8080 / Zero Render):
- Connects to local `tcp_socket_server` on `127.0.0.1:9000` using 14-byte FEFO
  binary frames (`server.packet_protocol.TcpJsonClient`).
- If port 9000 is not yet listening, launches `server.tcp_socket_server.serve_forever`
  (TCP :9000 + UDP Discovery :9001 + Interactive Console when stdin is a TTY)
  in a background thread so both the terminal console and Concept A UI run together.
- Loads the built Concept A React/Vite UI from local disk by inlining CSS/JS
  directly into HTML (`http_server=False`) and bridging via `ServerTcpBridgeApi`.
"""

from __future__ import annotations

import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

import webview
import webview.menu as wm

_REPO_ROOT = Path(__file__).resolve().parent.parent
if not getattr(sys, "frozen", False) and str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from server.packet_protocol import (
    DEFAULT_TCP_PORT,
    DEFAULT_UDP_PORT,
    TcpJsonClient,
)


def _resolve_runtime_paths() -> tuple[Path, Path, Path, Path, Path | None, Path]:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", exe_dir)).resolve()
    else:
        exe_dir = Path(__file__).resolve().parent
        bundle_dir = exe_dir.parent

    workspace_root: Path | None = None
    for cand in (exe_dir, exe_dir.parent):
        if (cand / "database" / "schema.sql").is_file() and (cand / "client" / "index.html").is_file():
            workspace_root = cand
            break

    if workspace_root is not None:
        db_dir = workspace_root / "database"
        db_path = db_dir / "food_management.db"
        schema_path = db_dir / "schema.sql"
        seed_path = db_dir / "seed_data.sql"
        static_root = workspace_root / "client"
        apk_cand = workspace_root / "android-app" / "FEFO-Mobile.apk"
        apk_path = (
            apk_cand
            if apk_cand.is_file()
            else (bundle_dir / "FEFO-Mobile.apk" if (bundle_dir / "FEFO-Mobile.apk").is_file() else None)
        )
        root_dir = workspace_root
    else:
        data_dir = exe_dir / "fefo_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        db_path = data_dir / "food_management.db"
        schema_path = bundle_dir / "database" / "schema.sql"
        seed_path = bundle_dir / "database" / "seed_data.sql"
        static_root = bundle_dir / "client"
        apk_cand = bundle_dir / "FEFO-Mobile.apk"
        apk_path = apk_cand if apk_cand.is_file() else None
        root_dir = bundle_dir

    return db_path, schema_path, seed_path, static_root, apk_path, root_dir


def _is_port_open(host: str, port: int, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _resolve_local_asset(static_root: Path, raw_ref: str) -> Path | None:
    ref = raw_ref.strip()
    lowered = ref.lower()
    if not ref or lowered.startswith(("http://", "https://", "//", "data:", "blob:")):
        return None
    clean = ref.split("?", 1)[0].split("#", 1)[0].lstrip("/")
    if clean.startswith("./"):
        clean = clean[2:]
    if not clean:
        return None
    root_resolved = static_root.resolve()
    candidate = (root_resolved / clean).resolve()
    if root_resolved not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def _build_inlined_concept_a_html(
    static_root: Path,
    app_mode: str,
    *,
    extra_globals: dict[str, Any] | None = None,
) -> str:
    """Read local `static_root/index.html` and inline local CSS/JS assets (Zero HTTP)."""
    index_path = static_root / "index.html"
    if not index_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp giao diện Concept A: {index_path}")

    html_text = index_path.read_text(encoding="utf-8")

    # Strip local manifest links to avoid WebView2 `about:blank` fetch warnings.
    html_text = re.sub(
        r"""<link\b[^>]*\brel\s*=\s*["']manifest["'][^>]*>""",
        "",
        html_text,
        flags=re.IGNORECASE,
    )

    def _replace_stylesheet(match: re.Match[str]) -> str:
        tag = match.group(0)
        if not re.search(r"""\brel\s*=\s*["']stylesheet["']""", tag, flags=re.IGNORECASE):
            return tag
        href_match = re.search(r"""\bhref\s*=\s*["']([^"']+)["']""", tag, flags=re.IGNORECASE)
        if not href_match:
            return tag
        asset_path = _resolve_local_asset(static_root, href_match.group(1))
        if asset_path is None:
            return tag
        css_text = asset_path.read_text(encoding="utf-8")
        return f"<style>\n{css_text}\n</style>"

    html_text = re.sub(
        r"<link\b[^>]*>",
        _replace_stylesheet,
        html_text,
        flags=re.IGNORECASE,
    )

    def _replace_script(match: re.Match[str]) -> str:
        open_tag = match.group(1)
        src_match = re.search(r"""\bsrc\s*=\s*["']([^"']+)["']""", open_tag, flags=re.IGNORECASE)
        if not src_match:
            return match.group(0)
        asset_path = _resolve_local_asset(static_root, src_match.group(1))
        if asset_path is None:
            return match.group(0)
        js_text = asset_path.read_text(encoding="utf-8")
        safe_js = re.sub(r"</script", r"<\/script", js_text, flags=re.IGNORECASE)
        is_module = bool(re.search(r"""\btype\s*=\s*["']module["']""", open_tag, flags=re.IGNORECASE))
        tag_start = '<script type="module">' if is_module else "<script>"
        return f"{tag_start}\n{safe_js}\n</script>"

    html_text = re.sub(
        r"(<script\b[^>]*>)\s*</script\s*>",
        _replace_script,
        html_text,
        flags=re.IGNORECASE,
    )

    assignments = [f"window.__FEFO_APP_MODE = {json.dumps(app_mode)};"]
    if extra_globals:
        for key, value in extra_globals.items():
            assignments.append(f"window.{key} = {json.dumps(value, ensure_ascii=False)};")
    inject_script = f"<script>{' '.join(assignments)}</script>"

    head_match = re.search(r"<head\b[^>]*>", html_text, flags=re.IGNORECASE)
    if head_match:
        idx = head_match.end()
        html_text = html_text[:idx] + "\n    " + inject_script + html_text[idx:]
    else:
        html_text = inject_script + "\n" + html_text

    return html_text


def _parse_json_object(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped or stripped == "null":
            return {}
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
        raise ValueError("JSON value must be an object.")
    raise ValueError("Expected JSON object or string.")


def _parse_action_and_query(method: str, path: str) -> tuple[str, dict[str, Any]]:
    clean_method = str(method or "GET").strip().upper()
    raw_path = str(path or "").strip()
    if raw_path.startswith("/"):
        split = urllib.parse.urlsplit(raw_path)
        clean_path = split.path or "/"
        query_dict = {
            k: vals[-1]
            for k, vals in urllib.parse.parse_qs(split.query, keep_blank_values=True).items()
            if vals
        }
        return f"{clean_method} {clean_path}", query_dict
    if raw_path:
        return raw_path, {}
    return clean_method, {}


def _unwrap_wire_data(res_payload: dict[str, Any], ok: bool) -> Any:
    if (
        ok
        and isinstance(res_payload.get("data"), list)
        and set(res_payload.keys()) == {"ok", "status_code", "total", "data"}
    ):
        return res_payload["data"]
    return res_payload


class ServerTcpBridgeApi:
    """pywebview `js_api` bridging Concept A UI to local TCP :9000 via `TcpJsonClient`."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_TCP_PORT,
        window_holder: dict[str, Any] | None = None,
    ) -> None:
        self._host = host
        self._port = int(port)
        self._window_holder = window_holder if window_holder is not None else {}
        self._lock = threading.RLock()
        self._client: TcpJsonClient | None = None
        self._client_id = f"srv-ui-{uuid.uuid4().hex[:6]}"
        self._device_name = f"Server Control UI ({socket.gethostname() or 'PC'})"
        self._role = "server"

        self._push_queue: queue.Queue[tuple[str, Any] | None] = queue.Queue()
        self._push_stop = threading.Event()
        self._push_worker = threading.Thread(
            target=self._push_dispatch_loop,
            name="fefo-server-ui-push-dispatch",
            daemon=True,
        )
        self._push_worker.start()

    def _push_dispatch_loop(self) -> None:
        while not self._push_stop.is_set():
            try:
                item = self._push_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            event_name, payload = item
            win = self._window_holder.get("win")
            if win is None:
                continue
            js = (
                "(function(ev, pl){"
                "if (typeof window.__onTcpPush === 'function') { window.__onTcpPush(ev, pl); }"
                f"}})({json.dumps(event_name)}, {json.dumps(payload, ensure_ascii=False, default=str)});"
            )
            try:
                win.evaluate_js(js)
            except Exception:
                pass

    def _on_tcp_push(self, push_payload: dict[str, Any]) -> None:
        if not isinstance(push_payload, dict):
            return
        event_name = str(push_payload.get("event") or push_payload.get("action") or "message")
        data = push_payload.get("data") if "data" in push_payload else push_payload
        self._push_queue.put((event_name, data))

    def _on_tcp_disconnect(self, reason: str) -> None:
        with self._lock:
            if self._client is not None and not self._client.is_connected:
                self._client = None
        self._push_queue.put(
            (
                "runtime_changed",
                {
                    "action": "server_stopped",
                    "runtime_control": {
                        "server_running": False,
                        "db_healthy": False,
                        "force_next_error": "NONE",
                    },
                },
            )
        )

    def _ensure_connected(self) -> TcpJsonClient:
        with self._lock:
            if (
                self._client is not None
                and self._client.is_connected
                and self._client.host == self._host
                and self._client.port == self._port
            ):
                return self._client
            if self._client is not None:
                self._client.close()
                self._client = None

            client = TcpJsonClient(
                host=self._host,
                port=self._port,
                client_id=self._client_id,
                device_name=self._device_name,
                role=self._role,
                timeout=30.0,
                on_push=self._on_tcp_push,
                on_disconnect=self._on_tcp_disconnect,
            )
            client.connect(send_hello=True)
            self._client = client
            return client

    def tcp_request(
        self,
        method: str,
        path: str,
        payload_json: Any = "{}",
        headers_json: Any = "{}",
    ) -> str:
        started = time.perf_counter()
        try:
            payload_dict = _parse_json_object(payload_json)
            raw_headers = _parse_json_object(headers_json)
            headers_dict = {str(k).lower(): str(v) for k, v in raw_headers.items() if v is not None}
            headers_dict.setdefault("x-client-role", self._role)
            headers_dict.setdefault("x-client-id", self._client_id)

            action_token, query_dict = _parse_action_and_query(method, path)
            client = self._ensure_connected()
            res_payload, meta = client.request_with_meta(
                action_token,
                payload_dict,
                query=query_dict,
                headers=headers_dict,
            )

            status_code = int(res_payload.get("status_code", 200 if res_payload.get("ok", True) else 500))
            ok = bool(res_payload.get("ok", status_code < 400)) and status_code < 400
            latency_ms = max(1, int(round(float(meta.get("rtt_ms", 1.0)))))
            result_obj = {
                "ok": ok,
                "status": status_code,
                "data": _unwrap_wire_data(res_payload, ok),
                "error": res_payload.get("error") if not ok else None,
                "code": res_payload.get("code"),
                "latency_ms": latency_ms,
            }
            return json.dumps(result_obj, ensure_ascii=False, default=str)
        except TimeoutError as exc:
            return json.dumps(
                {
                    "ok": False,
                    "status": 504,
                    "data": None,
                    "error": str(exc),
                    "code": "TIMEOUT",
                    "latency_ms": max(1, int(round((time.perf_counter() - started) * 1000.0))),
                },
                ensure_ascii=False,
            )
        except (ConnectionError, OSError) as exc:
            with self._lock:
                if self._client is not None:
                    self._client.close()
                    self._client = None
            return json.dumps(
                {
                    "ok": False,
                    "status": 0,
                    "data": None,
                    "error": str(exc),
                    "code": "NETWORK_DROP",
                    "latency_ms": max(1, int(round((time.perf_counter() - started) * 1000.0))),
                },
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps(
                {
                    "ok": False,
                    "status": 400,
                    "data": None,
                    "error": str(exc),
                    "code": "BAD_REQUEST",
                    "latency_ms": max(1, int(round((time.perf_counter() - started) * 1000.0))),
                },
                ensure_ascii=False,
            )

    def register_tcp_stream(
        self,
        client_id: str = "",
        device_name: str = "",
        role: str = "server",
    ) -> str:
        with self._lock:
            if client_id.strip():
                self._client_id = client_id.strip()
            if device_name.strip():
                self._device_name = device_name.strip()
            self._role = (role or "server").strip().lower() or "server"
            existing = self._client if (self._client is not None and self._client.is_connected) else None

        try:
            if existing is not None:
                existing.client_id = self._client_id
                existing.device_name = self._device_name
                existing.role = self._role
                existing.set_push_callback(self._on_tcp_push)
                hello_res = existing.request(
                    "HELLO",
                    {
                        "client_id": self._client_id,
                        "device_name": self._device_name,
                        "role": self._role,
                    },
                )
            else:
                client = self._ensure_connected()
                hello_res = client.server_hello
            return json.dumps(
                {
                    "ok": True,
                    "connected": True,
                    "client_id": self._client_id,
                    "device_name": self._device_name,
                    "role": self._role,
                    "host": self._host,
                    "port": self._port,
                    "hello": hello_res,
                },
                ensure_ascii=False,
                default=str,
            )
        except Exception as exc:
            return json.dumps(
                {"ok": False, "connected": False, "error": str(exc), "code": "NETWORK_DROP"},
                ensure_ascii=False,
            )

    def disconnect_tcp_client(self) -> str:
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None
        return json.dumps({"ok": True, "disconnected": True}, ensure_ascii=False)

    def shutdown(self) -> None:
        self._push_stop.set()
        self._push_queue.put(None)
        self.disconnect_tcp_client()


def _find_sibling_client_exe() -> Path | None:
    base = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent
    )
    for cand in (base / "FEFO-Client.exe", base.parent / "desktop-exe" / "FEFO-Client.exe"):
        if cand.is_file():
            return cand
    return None


def main() -> None:
    db_path, schema_path, seed_path, static_root, apk_path, root_dir = _resolve_runtime_paths()

    os.environ["FEFO_DB_PATH"] = str(db_path)
    os.environ["FEFO_SCHEMA_PATH"] = str(schema_path)
    os.environ["FEFO_SEED_PATH"] = str(seed_path)
    os.environ["FEFO_STATIC_ROOT"] = str(static_root)
    if apk_path is not None:
        os.environ["FEFO_APK_PATH"] = str(apk_path)

    owns_local_server = False
    server_stop_event = threading.Event()

    if not _is_port_open("127.0.0.1", DEFAULT_TCP_PORT):
        import server.tcp_socket_server as tcp_socket_server

        owns_local_server = True
        has_tty = bool(sys.stdin and sys.stdin.isatty())
        server_thread = threading.Thread(
            target=tcp_socket_server.serve_forever,
            kwargs={
                "host": "0.0.0.0",
                "port": DEFAULT_TCP_PORT,
                "udp_port": DEFAULT_UDP_PORT,
                "interactive": has_tty,
                "stop_event": server_stop_event,
            },
            name="fefo-tcp-socket-server",
            daemon=True,
        )
        server_thread.start()
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if _is_port_open("127.0.0.1", DEFAULT_TCP_PORT, timeout=0.25):
                break
            time.sleep(0.15)

    storage_dir = (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        / "FEFO_Desktop"
        / "ServerWebView2"
    )
    storage_dir.mkdir(parents=True, exist_ok=True)

    window_holder: dict[str, Any] = {"win": None}
    api = ServerTcpBridgeApi("127.0.0.1", DEFAULT_TCP_PORT, window_holder)

    inlined_html = _build_inlined_concept_a_html(
        static_root,
        "server",
        extra_globals={
            "__FEFO_TCP_HOST": "127.0.0.1",
            "__FEFO_TCP_PORT": DEFAULT_TCP_PORT,
            "__FEFO_UDP_PORT": DEFAULT_UDP_PORT,
            "__FEFO_DEVICE_NAME": f"Server Control UI ({socket.gethostname() or 'PC'})",
        },
    )

    window = webview.create_window(
        title=f"Maison FEFO — Packet Trace Inspector (TCP :{DEFAULT_TCP_PORT})",
        html=inlined_html,
        js_api=api,
        width=1360,
        height=860,
        min_size=(960, 620),
        maximized=True,
        background_color="#F5F1E8",
    )
    window_holder["win"] = window

    def open_desktop_client() -> None:
        client_exe = _find_sibling_client_exe()
        if client_exe is not None:
            subprocess.Popen([str(client_exe)], close_fds=True)
            return
        client_script = root_dir / "desktop-exe" / "client_desktop_app.py"
        if client_script.is_file():
            subprocess.Popen(
                [sys.executable, str(client_script)],
                cwd=str(root_dir),
                close_fds=True,
            )

    def open_console_client() -> None:
        console_script = root_dir / "client" / "tcp_client.py"
        if not console_script.is_file():
            return
        exe_path = Path(sys.executable)
        python_exe = sys.executable
        if exe_path.name.lower() == "pythonw.exe":
            sibling_python = exe_path.with_name("python.exe")
            if sibling_python.is_file():
                python_exe = str(sibling_python)
        kwargs: dict[str, Any] = {"cwd": str(root_dir)}
        if sys.platform == "win32" and hasattr(subprocess, "CREATE_NEW_CONSOLE"):
            kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE
        subprocess.Popen(
            [python_exe, str(console_script), "--port", str(DEFAULT_TCP_PORT)],
            **kwargs,
        )

    def quit_server() -> None:
        window.destroy()

    menu_items = [
        wm.Menu(
            "Hệ thống",
            [
                wm.MenuAction("Mở Desktop Client (client_desktop_app.py)", open_desktop_client),
                wm.MenuAction("Mở Console Client (tcp_client.py)", open_console_client),
                wm.MenuSeparator(),
                wm.MenuAction("Thoát", quit_server),
            ],
        ),
    ]

    try:
        webview.start(
            gui="edgechromium",
            menu=menu_items,
            http_server=False,
            private_mode=False,
            storage_path=str(storage_dir),
        )
    finally:
        api.shutdown()
        if owns_local_server:
            server_stop_event.set()
            try:
                from server.database import db

                db.close()
            except Exception:
                pass
            os._exit(0)


if __name__ == "__main__":
    main()
