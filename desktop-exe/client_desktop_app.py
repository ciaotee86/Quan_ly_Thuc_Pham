"""Native Windows Desktop Client Application (FEFO-Client.exe).

Pure Client Desktop App (zero direct DB access):
- Connects strictly over TCP/HTTP + Realtime SSE to the Python TCP Server (port 8080).
- Auto-connects to localhost:8080 (same PC) or last saved LAN Server IP.
- Built-in parallel Wi-Fi LAN Auto-Discovery screen when connecting from another PC.
- Hosts the full Desktop Client UI inside a native Windows Edge WebView2 window
  (no browser address bar, no browser tabs).
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import socket
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import webview
import webview.menu as wm

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "FEFO_Desktop"
CONFIG_FILE = CONFIG_DIR / "client_config.json"


def _format_base_url(host: str, port: int, scheme: str = "http") -> str:
    clean_scheme = "https" if scheme.lower() == "https" or port == 443 or host.endswith(".onrender.com") else "http"
    if (clean_scheme == "https" and port == 443) or (clean_scheme == "http" and port == 80):
        return f"{clean_scheme}://{host}"
    return f"{clean_scheme}://{host}:{port}"


def _load_saved_endpoint() -> tuple[str, int, str]:
    try:
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            host = str(data.get("host", DEFAULT_HOST)).strip() or DEFAULT_HOST
            scheme = str(data.get("scheme", "")).strip().lower()
            if not scheme:
                scheme = "https" if host.endswith(".onrender.com") else "http"
            port = int(data.get("port", 443 if scheme == "https" else DEFAULT_PORT))
            if 1 <= port <= 65535:
                return host, port, scheme
    except Exception:
        pass
    return DEFAULT_HOST, DEFAULT_PORT, "http"


def _save_endpoint(host: str, port: int, scheme: str = "http") -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(
            json.dumps({"host": host, "port": port, "scheme": scheme}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def _probe_fefo_server(host: str, port: int, timeout: float = 1.2, scheme: str = "http") -> dict[str, Any]:
    base = _format_base_url(host, port, scheme)
    url = f"{base}/api/status"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if payload.get("ok") or "simulation_date" in payload:
                    return {
                        "ok": True,
                        "host": host,
                        "port": port,
                        "scheme": "https" if base.startswith("https://") else "http",
                        "wifi_ssid": str(payload.get("wifi_ssid") or ""),
                        "lan_ip": str(payload.get("lan_ip") or host),
                    }
    except Exception:
        pass
    return {"ok": False, "host": host, "port": port, "scheme": scheme}


def _is_tcp_open(host: str, port: int, timeout: float = 0.28) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _local_ipv4_prefixes() -> list[str]:
    prefixes: list[str] = []
    # Primary route IP via UDP socket trick (no packets actually sent)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and "." in ip and not ip.startswith("127."):
                pref = ip.rsplit(".", 1)[0] + "."
                prefixes.append(pref)
    except OSError:
        pass
    # Also inspect all local host IPs
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and "." in ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                pref = ip.rsplit(".", 1)[0] + "."
                if pref not in prefixes:
                    prefixes.append(pref)
    except OSError:
        pass
    return prefixes


def _scan_lan_for_server(port: int) -> dict[str, Any]:
    candidates: list[str] = ["127.0.0.1"]
    saved_host, _, saved_scheme = _load_saved_endpoint()
    if saved_scheme == "http" and saved_host not in candidates:
        candidates.append(saved_host)
    for pref in _local_ipv4_prefixes():
        for i in range(1, 255):
            ip = f"{pref}{i}"
            if ip not in candidates:
                candidates.append(ip)

    def check_ip(ip: str) -> dict[str, Any] | None:
        if _is_tcp_open(ip, port, timeout=0.25):
            res = _probe_fefo_server(ip, port, timeout=0.9, scheme="http")
            if res.get("ok"):
                return res
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=40) as pool:
        futures = [pool.submit(check_ip, ip) for ip in candidates]
        for fut in concurrent.futures.as_completed(futures):
            found = fut.result()
            if found:
                for other in futures:
                    other.cancel()
                return found
    return {"ok": False, "error": f"Không tìm thấy Máy chủ FEFO trong mạng Wi-Fi (cổng {port})."}


def _build_client_url(host: str, port: int, scheme: str = "http") -> str:
    pc_name = socket.gethostname() or "Windows PC"
    device_label = urllib.parse.quote(f"{pc_name} (Desktop App .EXE)")
    base = _format_base_url(host, port, scheme)
    return f"{base}/?device={device_label}"


def _setup_page_html(initial_host: str, initial_port: int, banner_msg: str = "") -> str:
    safe_host = initial_host.replace('"', "&quot;")
    safe_msg = (banner_msg or "Nhập địa chỉ IP máy chủ hoặc bấm Tự động tìm Server trong mạng Wi-Fi.").replace("<", "&lt;")
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Kết nối Máy chủ FEFO</title>
<style>
  * {{ box-sizing: border-box; font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }}
  body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; background: #F1F5F9; color: #0F172A; }}
  .card {{ width: 460px; max-width: 92vw; background: #fff; border-radius: 16px; box-shadow: 0 12px 32px rgba(15,23,42,.10); overflow: hidden; border: 1px solid #E2E8F0; }}
  .hdr {{ background: linear-gradient(135deg, #0F766E, #115E59); color: #fff; padding: 24px 26px; }}
  .hdr small {{ color: #CCFBF1; font-weight: 700; letter-spacing: .06em; font-size: 11px; }}
  .hdr h1 {{ margin: 6px 0 4px; font-size: 21px; }}
  .hdr p {{ margin: 0; font-size: 13px; color: #E2F8F5; }}
  .body {{ padding: 22px 26px 26px; display: flex; flex-direction: column; gap: 14px; }}
  .banner {{ background: #CCFBF1; color: #115E59; border-radius: 10px; padding: 11px 13px; font-size: 13px; line-height: 1.45; }}
  .banner.err {{ background: #FEF2F2; color: #B91C1C; }}
  label {{ display: block; font-size: 13px; font-weight: 600; margin-bottom: 5px; color: #334155; }}
  .row {{ display: flex; gap: 10px; }}
  .row .grow {{ flex: 1; }}
  .row .port {{ width: 110px; }}
  input {{ width: 100%; height: 42px; padding: 0 12px; border-radius: 9px; border: 1px solid #CBD5E1; font-size: 14px; outline: none; }}
  input:focus {{ border-color: #0F766E; box-shadow: 0 0 0 3px rgba(15,118,110,.15); }}
  button {{ height: 44px; border: none; border-radius: 10px; font-size: 14px; font-weight: 600; cursor: pointer; transition: .15s; }}
  .btn-primary {{ background: #0F766E; color: #fff; }}
  .btn-primary:hover {{ background: #115E59; }}
  .btn-scan {{ background: #F0FDFA; color: #0F766E; border: 1px solid #99F6E4; }}
  .btn-scan:hover {{ background: #CCFBF1; }}
  button:disabled {{ opacity: .6; cursor: wait; }}
  .hint {{ font-size: 12px; color: #64748B; line-height: 1.5; border-top: 1px solid #E2E8F0; padding-top: 12px; }}
</style>
</head>
<body>
  <div class="card">
    <div class="hdr">
      <small>QUẢN LÝ THỰC PHẨM FEFO · DESKTOP CLIENT (.EXE)</small>
      <h1>Kết nối tới Máy chủ TCP</h1>
      <p>Ứng dụng PC đồng bộ thời gian thực qua TCP Socket &amp; SSE (không cần trình duyệt)</p>
    </div>
    <div class="body">
      <div id="banner" class="banner">{safe_msg}</div>
      <button id="btnScan" class="btn-scan" onclick="scanLan()">🔍 Tự động tìm Server trong mạng Wi-Fi (LAN)</button>
      <div class="row">
        <div class="grow">
          <label for="host">IP Máy chủ LAN hoặc link Render.com (https://...)</label>
          <input id="host" value="{safe_host}" placeholder="192.168.1.16 hoặc https://xxx.onrender.com" />
        </div>
        <div class="port">
          <label for="port">Cổng TCP</label>
          <input id="port" type="number" value="{initial_port}" />
        </div>
      </div>
      <button id="btnConn" class="btn-primary" onclick="doConnect()">Kết nối &amp; Mở Ứng dụng</button>
      <div class="hint">
        • Chạy cùng máy với <b>FEFO-Server.exe</b>: nhập <code>127.0.0.1</code> cổng <code>8080</code>.<br/>
        • Chạy qua <b>Wi-Fi LAN</b>: bấm <b>Tự động tìm Server</b> hoặc nhập IP LAN.<br/>
        • Chạy qua <b>Render.com (Internet)</b>: dán trực tiếp link <code>https://ten-app.onrender.com</code> rồi bấm Kết nối.
      </div>
    </div>
  </div>
<script>
  function setBanner(text, isErr) {{
    const el = document.getElementById('banner');
    el.textContent = text;
    el.className = isErr ? 'banner err' : 'banner';
  }}
  async function doConnect() {{
    const host = document.getElementById('host').value.trim();
    const port = parseInt(document.getElementById('port').value, 10) || 8080;
    if (!host) {{ setBanner('Vui lòng nhập IP máy chủ hợp lệ.', true); return; }}
    document.getElementById('btnConn').disabled = true;
    setBanner('Đang kết nối tới ' + host + ':' + port + '...', false);
    const res = await window.pywebview.api.connect(host, port);
    document.getElementById('btnConn').disabled = false;
    if (!res.ok) setBanner(res.error || 'Không kết nối được tới máy chủ.', true);
  }}
  async function scanLan() {{
    const port = parseInt(document.getElementById('port').value, 10) || 8080;
    document.getElementById('btnScan').disabled = true;
    setBanner('Đang quét mạng Wi-Fi LAN tìm Máy chủ FEFO cổng ' + port + '...', false);
    const res = await window.pywebview.api.scan_lan(port);
    document.getElementById('btnScan').disabled = false;
    if (res.ok) {{
      document.getElementById('host').value = res.host;
      document.getElementById('port').value = res.port;
      setBanner('Đã tìm thấy Máy chủ tại ' + res.host + ':' + res.port + '! Đang mở...', false);
      await window.pywebview.api.connect(res.host, res.port);
    }} else {{
      setBanner(res.error || 'Không tìm thấy máy chủ trong mạng LAN.', true);
    }}
  }}
</script>
</body>
</html>"""


def main() -> None:
    saved_host, saved_port, saved_scheme = _load_saved_endpoint()
    active_endpoint = {"host": saved_host, "port": saved_port, "scheme": saved_scheme}

    # Auto-detect reachable server right at startup (prefer saved, then localhost)
    initial_url: str | None = None
    for try_host, try_port, try_scheme in (
        (saved_host, saved_port, saved_scheme),
        ("127.0.0.1", DEFAULT_PORT, "http"),
    ):
        probe_timeout = 4.0 if try_scheme == "https" else 1.0
        probe = _probe_fefo_server(try_host, try_port, timeout=probe_timeout, scheme=try_scheme)
        if probe.get("ok"):
            active_endpoint["host"] = try_host
            active_endpoint["port"] = try_port
            active_endpoint["scheme"] = str(probe.get("scheme") or try_scheme)
            _save_endpoint(try_host, try_port, active_endpoint["scheme"])
            initial_url = _build_client_url(try_host, try_port, active_endpoint["scheme"])
            break

    storage_dir = CONFIG_DIR / "ClientWebView2"
    storage_dir.mkdir(parents=True, exist_ok=True)

    window_holder: dict[str, Any] = {"win": None}

    class ClientBridgeApi:
        def connect(self, host: str, port: int) -> dict[str, Any]:
            clean = str(host).strip()
            scheme = "http"
            resolved_port = int(port) if port else DEFAULT_PORT
            if clean.startswith("http://") or clean.startswith("https://"):
                parsed = urllib.parse.urlsplit(clean)
                scheme = parsed.scheme.lower()
                clean = parsed.hostname or ""
                if parsed.port:
                    resolved_port = parsed.port
                else:
                    resolved_port = 443 if scheme == "https" else 80
            else:
                if "/" in clean:
                    clean = clean.split("/", 1)[0]
                if ":" in clean:
                    parts = clean.split(":", 1)
                    clean = parts[0].strip()
                    try:
                        resolved_port = int(parts[1].strip())
                    except ValueError:
                        pass
                if clean.endswith(".onrender.com") or resolved_port == 443:
                    scheme = "https"
                    resolved_port = 443

            timeout_sec = 12.0 if scheme == "https" else 2.0
            probe = _probe_fefo_server(clean, resolved_port, timeout=timeout_sec, scheme=scheme)
            if not probe.get("ok"):
                extra = " (Nếu dùng Render Free đang ngủ, đợi 15–30s rồi bấm Kết nối lại!)" if scheme == "https" else ""
                return {
                    "ok": False,
                    "error": f"Chưa kết nối được tới {_format_base_url(clean, resolved_port, scheme)}.{extra}",
                }
            active_endpoint["host"] = clean
            active_endpoint["port"] = resolved_port
            active_endpoint["scheme"] = scheme
            _save_endpoint(clean, resolved_port, scheme)
            win = window_holder.get("win")
            if win is not None:
                win.load_url(_build_client_url(clean, resolved_port, scheme))
            return {"ok": True}

        def scan_lan(self, port: int) -> dict[str, Any]:
            return _scan_lan_for_server(int(port) if port else DEFAULT_PORT)

    api = ClientBridgeApi()

    if initial_url is not None:
        window = webview.create_window(
            title="Quản lý Thực phẩm FEFO — Desktop Client",
            url=initial_url,
            js_api=api,
            width=1280,
            height=820,
            min_size=(960, 640),
            background_color="#F8FAFC",
        )
    else:
        window = webview.create_window(
            title="Quản lý Thực phẩm FEFO — Desktop Client",
            html=_setup_page_html(
                saved_host if saved_scheme == "http" else _format_base_url(saved_host, saved_port, saved_scheme),
                saved_port,
                f"Chưa thấy Máy chủ tại {_format_base_url(saved_host, saved_port, saved_scheme)}. Hãy bật FEFO-Server.exe, bấm Tự động tìm Server, hoặc dán link Render.com.",
            ),
            js_api=api,
            width=1280,
            height=820,
            min_size=(960, 640),
            background_color="#F1F5F9",
        )

    window_holder["win"] = window

    def open_server_picker() -> None:
        cur_display = (
            active_endpoint["host"]
            if active_endpoint["scheme"] == "http"
            else _format_base_url(active_endpoint["host"], active_endpoint["port"], active_endpoint["scheme"])
        )
        window.load_html(
            _setup_page_html(
                cur_display,
                active_endpoint["port"],
                f"Đang cấu hình kết nối (hiện tại: {_format_base_url(active_endpoint['host'], active_endpoint['port'], active_endpoint['scheme'])}).",
            )
        )

    def reload_client() -> None:
        window.load_url(_build_client_url(active_endpoint["host"], active_endpoint["port"], active_endpoint["scheme"]))

    def quit_client() -> None:
        window.destroy()

    menu_items = [
        wm.Menu(
            "Kết nối",
            [
                wm.MenuAction("Đổi địa chỉ Server (IP LAN)", open_server_picker),
                wm.MenuAction("Tải lại ứng dụng", reload_client),
                wm.MenuSeparator(),
                wm.MenuAction("Thoát", quit_client),
            ],
        ),
    ]

    webview.start(
        gui="edgechromium",
        menu=menu_items,
        private_mode=False,
        storage_path=str(storage_dir),
    )


if __name__ == "__main__":
    main()
