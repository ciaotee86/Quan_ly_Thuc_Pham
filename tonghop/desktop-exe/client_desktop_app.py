"""Native Windows Desktop Client Application (FEFO-Client).

Pure TCP Socket Client Desktop App (Zero HTTP / Zero Port 8080 / Zero Render):
- Connects ONLY via `server.packet_protocol.TcpJsonClient` (14-byte FEFO Binary Frame)
  to `<IP_LAN>:9000`.
- Auto-connect order on startup:
  1) Saved LAN config `(host, 9000)` if reachable
  2) UDP LAN Broadcast Discovery (`discover_lan_servers(udp_port=9001, timeout=1.2)`)
  3) Local loopback `127.0.0.1:9000`
  If none are reachable, shows the local LAN setup page (`_setup_page_html`).
- Loads the Concept A Client UI from local disk by inlining CSS/JS directly into HTML
  (`http_server=False`) and bridging via `ClientTcpBridgeApi`.
"""

from __future__ import annotations

import json
import os
import queue
import re
import socket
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
    discover_lan_servers,
)

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "FEFO_Desktop"
CONFIG_FILE = CONFIG_DIR / "client_config.json"


def _resolve_static_root() -> Path:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", exe_dir)).resolve()
    else:
        exe_dir = Path(__file__).resolve().parent
        bundle_dir = exe_dir.parent

    for cand in (exe_dir, exe_dir.parent, bundle_dir):
        client_dir = cand / "client"
        if (client_dir / "index.html").is_file():
            return client_dir
    return bundle_dir / "client"


def _build_device_label(member_name: str = "") -> str:
    clean_member = member_name.strip()
    if clean_member:
        return f"{clean_member} (PC Desktop)"
    pc_name = socket.gethostname() or "Windows PC"
    return f"{pc_name} (PC Desktop)"


def _sanitize_host(raw_host: str) -> str:
    clean = str(raw_host or "").strip()
    if not clean or "onrender.com" in clean.lower():
        return "127.0.0.1"
    if "://" in clean:
        parsed = urllib.parse.urlsplit(clean)
        clean = parsed.hostname or "127.0.0.1"
    elif "/" in clean:
        clean = clean.split("/", 1)[0]
    if ":" in clean and not clean.startswith("["):
        clean = clean.split(":", 1)[0].strip()
    return clean or "127.0.0.1"


def _sanitize_port(raw_port: Any) -> int:
    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        return DEFAULT_TCP_PORT
    if port in (80, 443, 8080) or not (1 <= port <= 65535):
        return DEFAULT_TCP_PORT
    return port


def _load_saved_config() -> dict[str, Any]:
    try:
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            host = _sanitize_host(str(data.get("host", "127.0.0.1")))
            port = _sanitize_port(data.get("port", DEFAULT_TCP_PORT))
            member_name = str(data.get("member_name", "")).strip()
            return {"host": host, "port": port, "member_name": member_name}
    except Exception:
        pass
    return {"host": "127.0.0.1", "port": DEFAULT_TCP_PORT, "member_name": ""}


def _save_config(host: str, port: int, member_name: str = "") -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(
            json.dumps(
                {
                    "host": _sanitize_host(host),
                    "port": _sanitize_port(port),
                    "member_name": member_name.strip(),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass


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


def _setup_page_html(
    initial_host: str,
    initial_port: int,
    initial_member: str = "",
    banner_msg: str = "",
) -> str:
    safe_host = initial_host.replace('"', "&quot;")
    safe_member = initial_member.replace('"', "&quot;")
    safe_msg = (
        banner_msg
        or "Bấm Tìm Server LAN (UDP :9001) để tự dò máy chủ trong mạng gia đình, hoặc nhập IP LAN & cổng TCP 9000."
    ).replace("<", "&lt;")
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Kết nối Tủ lạnh Gia đình FEFO — TCP Socket :9000</title>
<style>
  * {{ box-sizing: border-box; font-family: "Be Vietnam Pro", "Segoe UI", system-ui, -apple-system, sans-serif; }}
  body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; background: #F5F1E8; color: #082421; }}
  .card {{ width: 520px; max-width: 94vw; background: #FFFDF8; border-radius: 16px; box-shadow: 0 14px 34px rgba(8,36,33,.12); overflow: hidden; border: 1px solid #DFD5C2; }}
  .hdr {{ background: linear-gradient(135deg, #082421, #0E3B35); color: #F5F1E8; padding: 22px 26px; border-bottom: 2px solid #C99F49; }}
  .hdr small {{ color: #E8C97E; font-weight: 700; letter-spacing: .07em; font-size: 11px; text-transform: uppercase; }}
  .hdr h1 {{ margin: 6px 0 4px; font-size: 20px; }}
  .hdr p {{ margin: 0; font-size: 13px; color: #D7E5E1; }}
  .body {{ padding: 20px 26px 24px; display: flex; flex-direction: column; gap: 13px; }}
  .banner {{ background: #ECF7F4; color: #0E3B35; border: 1px solid #BEE3DA; border-radius: 10px; padding: 10px 13px; font-size: 13px; line-height: 1.45; }}
  .banner.err {{ background: #FEF2F2; color: #B91C1C; border-color: #FECACA; }}
  label {{ display: block; font-size: 13px; font-weight: 600; margin-bottom: 5px; color: #1E3A36; }}
  .row {{ display: flex; gap: 10px; }}
  .row .grow {{ flex: 1; }}
  .row .port {{ width: 110px; }}
  input {{ width: 100%; height: 42px; padding: 0 12px; border-radius: 9px; border: 1px solid #CFC3AC; font-size: 14px; background: #FFFFFF; color: #082421; outline: none; }}
  input:focus {{ border-color: #0E3B35; box-shadow: 0 0 0 3px rgba(201,159,73,.22); }}
  .chips {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }}
  .chip {{ background: #F5F1E8; color: #082421; border: 1px solid #DFD5C2; border-radius: 999px; padding: 4px 12px; font-size: 12px; font-weight: 600; cursor: pointer; }}
  .chip:hover {{ background: #EFE6D2; border-color: #C99F49; }}
  button.act {{ height: 44px; border: none; border-radius: 10px; font-size: 14px; font-weight: 600; cursor: pointer; transition: .15s; }}
  .btn-primary {{ background: #082421; color: #F5F1E8; width: 100%; border: 1px solid #C99F49; }}
  .btn-primary:hover {{ background: #0E3B35; }}
  .btn-scan {{ background: #EFE6D2; color: #082421; border: 1px solid #C99F49; width: 100%; }}
  .btn-scan:hover {{ background: #E7DAC0; }}
  button:disabled {{ opacity: .6; cursor: wait; }}
  .hint {{ font-size: 12px; color: #4B5E5A; line-height: 1.5; border-top: 1px solid #E5DCCB; padding-top: 10px; }}
  code {{ font-family: "JetBrains Mono", Consolas, monospace; background: #F5F1E8; padding: 1px 5px; border-radius: 4px; }}
</style>
</head>
<body>
  <div class="card">
    <div class="hdr">
      <small>MAISON FEFO · PURE TCP SOCKET CLIENT</small>
      <h1>Cấu hình Thành viên &amp; Kết nối LAN</h1>
      <p>Giao tiếp trực tiếp TCP Binary Frame 14B (cổng {DEFAULT_TCP_PORT}) &amp; UDP Discovery (cổng {DEFAULT_UDP_PORT})</p>
    </div>
    <div class="body">
      <div id="banner" class="banner">{safe_msg}</div>
      <div>
        <label for="member">Tên thành viên gia đình (hiện trên Nhật ký Audit)</label>
        <input id="member" value="{safe_member}" placeholder="Ví dụ: Mẹ, Bố, Quang, Chị Hai..." />
        <div class="chips">
          <span class="chip" onclick="setMember('Mẹ')">Mẹ</span>
          <span class="chip" onclick="setMember('Bố')">Bố</span>
          <span class="chip" onclick="setMember('Quang')">Quang</span>
          <span class="chip" onclick="setMember('Gia đình')">Gia đình</span>
        </div>
      </div>
      <button id="btnScan" class="act btn-scan" onclick="scanLan()">📡 Tìm Server LAN (UDP :{DEFAULT_UDP_PORT})</button>
      <div class="row">
        <div class="grow">
          <label for="host">IP LAN Máy chủ</label>
          <input id="host" value="{safe_host}" placeholder="192.168.1.10 hoặc 127.0.0.1" />
        </div>
        <div class="port">
          <label for="port">Cổng TCP</label>
          <input id="port" type="number" value="{initial_port}" />
        </div>
      </div>
      <button id="btnConn" class="act btn-primary" onclick="doConnect()">Kết nối TCP Socket (:{DEFAULT_TCP_PORT})</button>
      <div class="hint">
        • Hệ thống sử dụng giao thức thuần <code>FEFO</code> Frame 14B trên TCP <code>:{DEFAULT_TCP_PORT}</code> (không dùng HTTP).<br/>
        • Nếu máy chủ đang chạy ở máy khác cùng Wi-Fi, bấm <b>Tìm Server LAN (UDP :{DEFAULT_UDP_PORT})</b>.
      </div>
    </div>
  </div>
<script>
  function setMember(name) {{ document.getElementById('member').value = name; }}
  function setBanner(text, isErr) {{
    const el = document.getElementById('banner');
    el.textContent = text;
    el.className = isErr ? 'banner err' : 'banner';
  }}
  async function doConnect() {{
    const host = document.getElementById('host').value.trim();
    const port = parseInt(document.getElementById('port').value, 10) || {DEFAULT_TCP_PORT};
    const member = document.getElementById('member').value.trim();
    if (!host) {{ setBanner('Vui lòng nhập IP LAN Máy chủ hợp lệ.', true); return; }}
    document.getElementById('btnConn').disabled = true;
    setBanner('Đang bắt tay TCP Frame 14B tới ' + host + ':' + port + '...', false);
    const res = await window.pywebview.api.connect(host, port, member);
    document.getElementById('btnConn').disabled = false;
    if (!res.ok) setBanner(res.error || 'Không kết nối được tới máy chủ TCP.', true);
  }}
  async function scanLan() {{
    document.getElementById('btnScan').disabled = true;
    setBanner('Đang phát UDP Broadcast FEFO_DISCOVER tới cổng {DEFAULT_UDP_PORT}...', false);
    const res = await window.pywebview.api.scan_lan({DEFAULT_UDP_PORT});
    document.getElementById('btnScan').disabled = false;
    if (res.ok) {{
      document.getElementById('host').value = res.host;
      document.getElementById('port').value = res.port;
      setBanner('Đã tìm thấy Máy chủ LAN tại ' + res.host + ':' + res.port + '! Đang kết nối...', false);
      await doConnect();
    }} else {{
      setBanner(res.error || 'Không tìm thấy máy chủ LAN qua UDP :{DEFAULT_UDP_PORT}.', true);
    }}
  }}
</script>
</body>
</html>"""


class ClientTcpBridgeApi:
    """pywebview `js_api` bridging Concept A Client UI to `<IP_LAN>:9000` over `TcpJsonClient`."""

    def __init__(
        self,
        static_root: Path,
        active_endpoint: dict[str, Any],
        window_holder: dict[str, Any],
        initial_client: TcpJsonClient | None = None,
        *,
        role: str = "client",
        app_mode: str = "client",
        window_title_prefix: str = "Maison FEFO — Desktop Client",
    ) -> None:
        self._static_root = static_root
        self._active_endpoint = active_endpoint
        self._window_holder = window_holder
        self._lock = threading.RLock()
        self._client: TcpJsonClient | None = initial_client
        self._role = (role or "client").strip().lower() or "client"
        self._app_mode = (app_mode or "client").strip().lower() or "client"
        self._window_title_prefix = window_title_prefix
        default_prefix = "dsk-adm" if self._role == "admin" else "dsk-cli"
        self._client_id = (
            initial_client.client_id
            if initial_client is not None
            else f"{default_prefix}-{uuid.uuid4().hex[:6]}"
        )
        member_label = str(active_endpoint.get("member_name", ""))
        self._device_name = (
            f"FEFO-Admin ({socket.gethostname() or 'PC'})"
            if self._role == "admin" and not member_label.strip()
            else _build_device_label(member_label)
        )

        self._push_queue: queue.Queue[tuple[str, Any] | None] = queue.Queue()
        self._push_stop = threading.Event()
        self._push_worker = threading.Thread(
            target=self._push_dispatch_loop,
            name="fefo-client-ui-push-dispatch",
            daemon=True,
        )
        self._push_worker.start()

        if self._client is not None:
            self._client.set_push_callback(self._on_tcp_push)
            self._client._on_disconnect = self._on_tcp_disconnect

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

    def _build_client_html(self) -> str:
        host = str(self._active_endpoint.get("host") or "127.0.0.1")
        port = int(self._active_endpoint.get("port") or DEFAULT_TCP_PORT)
        return _build_inlined_concept_a_html(
            self._static_root,
            self._app_mode,
            extra_globals={
                "__FEFO_TCP_HOST": host,
                "__FEFO_TCP_PORT": port,
                "__FEFO_UDP_PORT": DEFAULT_UDP_PORT,
                "__FEFO_DEVICE_NAME": self._device_name,
            },
        )

    def _ensure_connected(self) -> TcpJsonClient:
        with self._lock:
            host = str(self._active_endpoint.get("host") or "127.0.0.1")
            port = int(self._active_endpoint.get("port") or DEFAULT_TCP_PORT)
            if (
                self._client is not None
                and self._client.is_connected
                and self._client.host == host
                and self._client.port == port
            ):
                return self._client

            if self._client is not None:
                self._client.close()
                self._client = None

            client = TcpJsonClient(
                host=host,
                port=port,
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
        role: str = "",
    ) -> str:
        with self._lock:
            if client_id.strip():
                self._client_id = client_id.strip()
            if device_name.strip():
                self._device_name = device_name.strip()
            if role.strip():
                self._role = role.strip().lower()
            host = str(self._active_endpoint.get("host") or "127.0.0.1")
            port = int(self._active_endpoint.get("port") or DEFAULT_TCP_PORT)
            existing = (
                self._client
                if (
                    self._client is not None
                    and self._client.is_connected
                    and self._client.host == host
                    and self._client.port == port
                )
                else None
            )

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
                    "host": host,
                    "port": port,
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

    def connect(
        self,
        host: str,
        port: int = DEFAULT_TCP_PORT,
        member_name: str = "",
    ) -> dict[str, Any]:
        clean_host = _sanitize_host(host)
        resolved_port = _sanitize_port(port)
        clean_member = str(member_name or "").strip()
        device_label = (
            f"FEFO-Admin ({socket.gethostname() or 'PC'})"
            if self._role == "admin" and not clean_member
            else _build_device_label(clean_member)
        )

        new_client = TcpJsonClient(
            host=clean_host,
            port=resolved_port,
            client_id=self._client_id,
            device_name=device_label,
            role=self._role,
            timeout=2.0,
            on_push=self._on_tcp_push,
            on_disconnect=self._on_tcp_disconnect,
        )
        try:
            hello_res = new_client.connect(send_hello=True)
            if not isinstance(hello_res, dict) or not hello_res.get("ok"):
                new_client.close()
                return {
                    "ok": False,
                    "error": f"Máy chủ {clean_host}:{resolved_port} không phản hồi HELLO FEFO hợp lệ.",
                }
        except Exception as exc:
            new_client.close()
            return {
                "ok": False,
                "error": f"Chưa kết nối được TCP Socket tới {clean_host}:{resolved_port}: {exc}",
            }

        with self._lock:
            if self._client is not None:
                self._client.close()
            new_client.timeout = 30.0
            self._client = new_client
            self._device_name = device_label
            self._active_endpoint["host"] = clean_host
            self._active_endpoint["port"] = resolved_port
            self._active_endpoint["member_name"] = clean_member

        _save_config(clean_host, resolved_port, clean_member)
        win = self._window_holder.get("win")
        if win is not None:
            win.set_title(f"{self._window_title_prefix} ({clean_host}:{resolved_port})")
            win.load_html(self._build_client_html())
        return {"ok": True, "host": clean_host, "port": resolved_port}

    def scan_lan(self, udp_port: int = DEFAULT_UDP_PORT) -> dict[str, Any]:
        target_udp = int(udp_port) if udp_port else DEFAULT_UDP_PORT
        servers = discover_lan_servers(udp_port=target_udp, timeout=1.2)
        if not servers:
            return {
                "ok": False,
                "error": f"Không tìm thấy Máy chủ FEFO nào phản hồi UDP Discovery (:{target_udp}). Hãy kiểm tra Server đang chạy TCP :{DEFAULT_TCP_PORT}!",
            }
        first = servers[0]
        return {
            "ok": True,
            "host": str(first.get("lan_ip") or first.get("source_ip") or "127.0.0.1"),
            "port": int(first.get("tcp_port") or DEFAULT_TCP_PORT),
            "wifi_ssid": str(first.get("wifi_ssid") or ""),
            "servers": servers,
        }

    def shutdown(self) -> None:
        self._push_stop.set()
        self._push_queue.put(None)
        self.disconnect_tcp_client()


def _try_connect_endpoint(
    host: str,
    port: int,
    member_name: str,
    timeout: float = 1.2,
    *,
    role: str = "client",
) -> TcpJsonClient | None:
    clean_role = (role or "client").strip().lower() or "client"
    id_prefix = "dsk-adm" if clean_role == "admin" else "dsk-cli"
    dev_label = (
        f"FEFO-Admin ({socket.gethostname() or 'PC'})"
        if clean_role == "admin" and not member_name.strip()
        else _build_device_label(member_name)
    )
    client = TcpJsonClient(
        host=host,
        port=port,
        client_id=f"{id_prefix}-{uuid.uuid4().hex[:6]}",
        device_name=dev_label,
        role=clean_role,
        timeout=timeout,
    )
    try:
        hello_res = client.connect(send_hello=True)
        if isinstance(hello_res, dict) and hello_res.get("ok"):
            client.timeout = 30.0
            return client
    except Exception:
        pass
    client.close()
    return None


def _auto_connect_startup(
    active_endpoint: dict[str, Any],
    *,
    role: str = "client",
) -> TcpJsonClient | None:
    """Auto-connect order: (1) saved LAN config, (2) UDP :9001 discovery, (3) 127.0.0.1:9000."""
    member_name = str(active_endpoint.get("member_name") or "")
    saved_host = _sanitize_host(str(active_endpoint.get("host") or "127.0.0.1"))
    saved_port = _sanitize_port(active_endpoint.get("port", DEFAULT_TCP_PORT))
    tried: set[tuple[str, int]] = set()

    # (1) Saved LAN config
    if saved_host:
        tried.add((saved_host, saved_port))
        client = _try_connect_endpoint(saved_host, saved_port, member_name, timeout=1.0, role=role)
        if client is not None:
            active_endpoint["host"] = saved_host
            active_endpoint["port"] = saved_port
            _save_config(saved_host, saved_port, member_name)
            return client

    # (2) UDP Discovery (:9001)
    discovered = discover_lan_servers(udp_port=DEFAULT_UDP_PORT, timeout=1.2)
    for srv in discovered:
        lan_host = str(srv.get("lan_ip") or srv.get("source_ip") or "").strip()
        tcp_port = _sanitize_port(srv.get("tcp_port", DEFAULT_TCP_PORT))
        if not lan_host or (lan_host, tcp_port) in tried:
            continue
        tried.add((lan_host, tcp_port))
        client = _try_connect_endpoint(lan_host, tcp_port, member_name, timeout=1.2, role=role)
        if client is not None:
            active_endpoint["host"] = lan_host
            active_endpoint["port"] = tcp_port
            _save_config(lan_host, tcp_port, member_name)
            return client

    # (3) Loopback fallback (127.0.0.1:9000)
    fallback = ("127.0.0.1", DEFAULT_TCP_PORT)
    if fallback not in tried:
        client = _try_connect_endpoint(fallback[0], fallback[1], member_name, timeout=1.0, role=role)
        if client is not None:
            active_endpoint["host"] = fallback[0]
            active_endpoint["port"] = fallback[1]
            _save_config(fallback[0], fallback[1], member_name)
            return client

    return None


def launch_desktop_app(
    *,
    role: str = "client",
    app_mode: str = "client",
    window_title_prefix: str = "Maison FEFO — Desktop Client",
    storage_folder: str = "ClientWebView2",
) -> None:
    static_root = _resolve_static_root()
    cfg = _load_saved_config()
    active_endpoint = dict(cfg)

    initial_client = _auto_connect_startup(active_endpoint, role=role)

    storage_dir = CONFIG_DIR / storage_folder
    storage_dir.mkdir(parents=True, exist_ok=True)

    window_holder: dict[str, Any] = {"win": None}
    api = ClientTcpBridgeApi(
        static_root,
        active_endpoint,
        window_holder,
        initial_client,
        role=role,
        app_mode=app_mode,
        window_title_prefix=window_title_prefix,
    )

    if initial_client is not None:
        initial_title = f"{window_title_prefix} ({active_endpoint['host']}:{active_endpoint['port']})"
        initial_html = api._build_client_html()
        bg_color = "#F5F1E8"
    else:
        initial_title = f"{window_title_prefix} — Kết nối Server LAN (:9000)"
        initial_html = _setup_page_html(
            active_endpoint["host"],
            active_endpoint["port"],
            active_endpoint["member_name"],
            "Chưa tìm thấy Server TCP :9000 tự động. Bấm Tìm Server LAN (UDP :9001) hoặc nhập IP LAN.",
        )
        bg_color = "#F5F1E8"

    window = webview.create_window(
        title=initial_title,
        html=initial_html,
        js_api=api,
        width=1320 if role == "admin" else 1280,
        height=840 if role == "admin" else 820,
        min_size=(960, 640),
        background_color=bg_color,
    )
    window_holder["win"] = window

    def scan_and_connect_lan() -> None:
        res = api.scan_lan(DEFAULT_UDP_PORT)
        if res.get("ok"):
            conn_res = api.connect(
                str(res["host"]),
                int(res["port"]),
                str(active_endpoint.get("member_name") or ""),
            )
            if conn_res.get("ok"):
                return
        open_server_picker()

    def open_server_picker() -> None:
        api.disconnect_tcp_client()
        window.set_title(f"{window_title_prefix} — Kết nối Server LAN (:9000)")
        window.load_html(
            _setup_page_html(
                str(active_endpoint.get("host") or "127.0.0.1"),
                int(active_endpoint.get("port") or DEFAULT_TCP_PORT),
                str(active_endpoint.get("member_name") or ""),
                f"Máy chủ hiện tại: {active_endpoint.get('host')}:{active_endpoint.get('port')}. "
                "Bạn có thể đổi Tên hiển thị, quét UDP :9001 hoặc nhập IP LAN khác.",
            )
        )

    def reload_client() -> None:
        res = api.connect(
            str(active_endpoint.get("host") or "127.0.0.1"),
            int(active_endpoint.get("port") or DEFAULT_TCP_PORT),
            str(active_endpoint.get("member_name") or ""),
        )
        if not res.get("ok"):
            open_server_picker()

    def quit_client() -> None:
        window.destroy()

    menu_items = [
        wm.Menu(
            "Kết nối",
            [
                wm.MenuAction("Quét & Kết nối Server LAN (UDP :9001)", scan_and_connect_lan),
                wm.MenuAction("Đổi Tên hiển thị / Đổi IP Server", open_server_picker),
                wm.MenuSeparator(),
                wm.MenuAction("Tải lại", reload_client),
                wm.MenuAction("Thoát", quit_client),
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


def main() -> None:
    launch_desktop_app(
        role="client",
        app_mode="client",
        window_title_prefix="Maison FEFO — Desktop Client",
        storage_folder="ClientWebView2",
    )


if __name__ == "__main__":
    main()
