"""Native Windows Desktop Client Application (FEFO-Client.exe).

Pure Client Desktop App (zero direct DB access):
- Defaults to Family Cloud Server (https://fefo-quan-ly-thuc-pham.onrender.com) for 0-config family use.
- Supports 1-click switching between Cloud (Internet) and Local LAN Server (:8080).
- Remembers Family Member Name (e.g. "Mẹ", "Bố", "Quang") for clear Audit Log attribution.
- Built-in parallel Wi-Fi LAN Auto-Discovery when connecting to a local PC server.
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

DEFAULT_CLOUD_HOST = "fefo-quan-ly-thuc-pham.onrender.com"
DEFAULT_CLOUD_PORT = 443
DEFAULT_CLOUD_SCHEME = "https"
DEFAULT_LAN_PORT = 8080

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "FEFO_Desktop"
CONFIG_FILE = CONFIG_DIR / "client_config.json"


def _format_base_url(host: str, port: int, scheme: str = "http") -> str:
    clean_scheme = "https" if scheme.lower() == "https" or port == 443 or host.endswith(".onrender.com") else "http"
    if (clean_scheme == "https" and port == 443) or (clean_scheme == "http" and port == 80):
        return f"{clean_scheme}://{host}"
    return f"{clean_scheme}://{host}:{port}"


def _load_saved_config() -> dict[str, Any]:
    try:
        if CONFIG_FILE.is_file():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            host = str(data.get("host", DEFAULT_CLOUD_HOST)).strip() or DEFAULT_CLOUD_HOST
            scheme = str(data.get("scheme", "")).strip().lower()
            if not scheme:
                scheme = "https" if host.endswith(".onrender.com") else "http"
            port = int(data.get("port", 443 if scheme == "https" else DEFAULT_LAN_PORT))
            member_name = str(data.get("member_name", "")).strip()
            if 1 <= port <= 65535:
                return {"host": host, "port": port, "scheme": scheme, "member_name": member_name}
    except Exception:
        pass
    return {
        "host": DEFAULT_CLOUD_HOST,
        "port": DEFAULT_CLOUD_PORT,
        "scheme": DEFAULT_CLOUD_SCHEME,
        "member_name": "",
    }


def _save_config(host: str, port: int, scheme: str, member_name: str = "") -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(
            json.dumps(
                {"host": host, "port": port, "scheme": scheme, "member_name": member_name.strip()},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass


def _probe_fefo_server(host: str, port: int, timeout: float = 1.5, scheme: str = "http") -> dict[str, Any]:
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
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and "." in ip and not ip.startswith("127."):
                prefixes.append(ip.rsplit(".", 1)[0] + ".")
    except OSError:
        pass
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
    cfg = _load_saved_config()
    if cfg["scheme"] == "http" and cfg["host"] not in candidates:
        candidates.append(cfg["host"])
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
    return {"ok": False, "error": f"Không tìm thấy Máy chủ LAN trong mạng Wi-Fi (cổng {port}). Bạn có thể dùng Cloud Gia đình!"}


def _build_client_url(host: str, port: int, scheme: str = "https", member_name: str = "") -> str:
    clean_member = member_name.strip()
    if clean_member:
        label = f"{clean_member} (PC App .EXE)"
    else:
        pc_name = socket.gethostname() or "Windows PC"
        label = f"{pc_name} (PC App .EXE)"
    device_label = urllib.parse.quote(label)
    base = _format_base_url(host, port, scheme)
    return f"{base}/?mode=client&device={device_label}"


def _setup_page_html(
    initial_host: str,
    initial_port: int,
    initial_member: str = "",
    banner_msg: str = "",
) -> str:
    safe_host = initial_host.replace('"', "&quot;")
    safe_member = initial_member.replace('"', "&quot;")
    safe_msg = (banner_msg or "Chọn Cloud Gia đình để dùng ngay qua Internet, hoặc Tìm LAN để kết nối tại nhà.").replace("<", "&lt;")
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Kết nối Tủ lạnh Gia đình FEFO</title>
<style>
  * {{ box-sizing: border-box; font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }}
  body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; background: #F1F5F9; color: #0F172A; }}
  .card {{ width: 500px; max-width: 94vw; background: #fff; border-radius: 16px; box-shadow: 0 12px 32px rgba(15,23,42,.10); overflow: hidden; border: 1px solid #E2E8F0; }}
  .hdr {{ background: linear-gradient(135deg, #0F766E, #115E59); color: #fff; padding: 22px 26px; }}
  .hdr small {{ color: #CCFBF1; font-weight: 700; letter-spacing: .06em; font-size: 11px; }}
  .hdr h1 {{ margin: 6px 0 4px; font-size: 20px; }}
  .hdr p {{ margin: 0; font-size: 13px; color: #E2F8F5; }}
  .body {{ padding: 20px 26px 24px; display: flex; flex-direction: column; gap: 13px; }}
  .banner {{ background: #CCFBF1; color: #115E59; border-radius: 10px; padding: 10px 13px; font-size: 13px; line-height: 1.45; }}
  .banner.err {{ background: #FEF2F2; color: #B91C1C; }}
  label {{ display: block; font-size: 13px; font-weight: 600; margin-bottom: 5px; color: #334155; }}
  .row {{ display: flex; gap: 10px; }}
  .row .grow {{ flex: 1; }}
  .row .port {{ width: 105px; }}
  input {{ width: 100%; height: 42px; padding: 0 12px; border-radius: 9px; border: 1px solid #CBD5E1; font-size: 14px; outline: none; }}
  input:focus {{ border-color: #0F766E; box-shadow: 0 0 0 3px rgba(15,118,110,.15); }}
  .chips {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }}
  .chip {{ background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; border-radius: 999px; padding: 4px 12px; font-size: 12px; font-weight: 600; cursor: pointer; }}
  .chip:hover {{ background: #CCFBF1; color: #0F766E; border-color: #5EEAD4; }}
  button.act {{ height: 44px; border: none; border-radius: 10px; font-size: 14px; font-weight: 600; cursor: pointer; transition: .15s; }}
  .btn-primary {{ background: #0F766E; color: #fff; width: 100%; }}
  .btn-primary:hover {{ background: #115E59; }}
  .btn-cloud {{ background: #0D9488; color: #fff; flex: 1; }}
  .btn-cloud:hover {{ background: #0F766E; }}
  .btn-scan {{ background: #F0FDFA; color: #0F766E; border: 1px solid #99F6E4; flex: 1; }}
  .btn-scan:hover {{ background: #CCFBF1; }}
  button:disabled {{ opacity: .6; cursor: wait; }}
  .hint {{ font-size: 12px; color: #64748B; line-height: 1.5; border-top: 1px solid #E2E8F0; padding-top: 10px; }}
</style>
</head>
<body>
  <div class="card">
    <div class="hdr">
      <small>QUẢN LÝ THỰC PHẨM GIA ĐÌNH · DESKTOP APP (.EXE)</small>
      <h1>Cấu hình Thành viên &amp; Kết nối Server</h1>
      <p>Đồng bộ tủ lạnh gia đình theo thời gian thực qua Cloud (Render + Turso) hoặc LAN nội bộ</p>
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
      <div class="row">
        <button id="btnCloud" class="act btn-cloud" onclick="useCloud()">☁️ Cloud Gia đình</button>
        <button id="btnScan" class="act btn-scan" onclick="scanLan()">🏠 Tìm Server LAN</button>
      </div>
      <div class="row">
        <div class="grow">
          <label for="host">Địa chỉ Server (Cloud HTTPS hoặc IP LAN)</label>
          <input id="host" value="{safe_host}" placeholder="https://fefo-quan-ly-thuc-pham.onrender.com" />
        </div>
        <div class="port">
          <label for="port">Cổng</label>
          <input id="port" type="number" value="{initial_port}" />
        </div>
      </div>
      <button id="btnConn" class="act btn-primary" onclick="doConnect()">Kết nối &amp; Mở Tủ lạnh Gia đình</button>
      <div class="hint">
        • <b>Cloud Gia đình</b>: dùng mọi lúc mọi nơi qua Internet, không cần bật máy chủ ở nhà.<br/>
        • <b>Server LAN</b>: chạy cùng <b>FEFO-Server.exe</b> trong mạng Wi-Fi gia đình (cổng <code>8080</code>).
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
  async function useCloud() {{
    document.getElementById('host').value = 'https://{DEFAULT_CLOUD_HOST}';
    document.getElementById('port').value = '443';
    await doConnect();
  }}
  async function doConnect() {{
    const host = document.getElementById('host').value.trim();
    const port = parseInt(document.getElementById('port').value, 10) || 443;
    const member = document.getElementById('member').value.trim();
    if (!host) {{ setBanner('Vui lòng nhập địa chỉ Server hợp lệ.', true); return; }}
    document.getElementById('btnConn').disabled = true;
    setBanner('Đang kết nối tới ' + host + '...', false);
    const res = await window.pywebview.api.connect(host, port, member);
    document.getElementById('btnConn').disabled = false;
    if (!res.ok) setBanner(res.error || 'Không kết nối được tới máy chủ.', true);
  }}
  async function scanLan() {{
    document.getElementById('btnScan').disabled = true;
    setBanner('Đang quét mạng Wi-Fi LAN tìm Máy chủ FEFO cổng 8080...', false);
    const res = await window.pywebview.api.scan_lan(8080);
    document.getElementById('btnScan').disabled = false;
    if (res.ok) {{
      document.getElementById('host').value = res.host;
      document.getElementById('port').value = res.port;
      setBanner('Đã tìm thấy Máy chủ LAN tại ' + res.host + ':' + res.port + '! Đang mở...', false);
      await doConnect();
    }} else {{
      setBanner(res.error || 'Không tìm thấy máy chủ LAN.', true);
    }}
  }}
</script>
</body>
</html>"""


def main() -> None:
    cfg = _load_saved_config()
    active_endpoint = dict(cfg)

    # Auto-connect on startup: prefer saved server (defaults to Family Cloud), fallback to localhost:8080
    initial_url: str | None = None
    candidates = [
        (cfg["host"], cfg["port"], cfg["scheme"]),
        (DEFAULT_CLOUD_HOST, DEFAULT_CLOUD_PORT, DEFAULT_CLOUD_SCHEME),
        ("127.0.0.1", DEFAULT_LAN_PORT, "http"),
    ]
    seen: set[tuple[str, int, str]] = set()
    for try_host, try_port, try_scheme in candidates:
        key = (try_host, try_port, try_scheme)
        if key in seen:
            continue
        seen.add(key)
        probe_timeout = 18.0 if try_scheme == "https" else 1.0
        probe = _probe_fefo_server(try_host, try_port, timeout=probe_timeout, scheme=try_scheme)
        if probe.get("ok"):
            active_endpoint["host"] = try_host
            active_endpoint["port"] = try_port
            active_endpoint["scheme"] = str(probe.get("scheme") or try_scheme)
            _save_config(
                active_endpoint["host"],
                active_endpoint["port"],
                active_endpoint["scheme"],
                active_endpoint["member_name"],
            )
            initial_url = _build_client_url(
                active_endpoint["host"],
                active_endpoint["port"],
                active_endpoint["scheme"],
                active_endpoint["member_name"],
            )
            break

    storage_dir = CONFIG_DIR / "ClientWebView2"
    storage_dir.mkdir(parents=True, exist_ok=True)

    window_holder: dict[str, Any] = {"win": None}

    class ClientBridgeApi:
        def connect(self, host: str, port: int, member_name: str = "") -> dict[str, Any]:
            clean = str(host).strip()
            scheme = "http"
            resolved_port = int(port) if port else DEFAULT_LAN_PORT
            if clean.startswith("http://") or clean.startswith("https://"):
                parsed = urllib.parse.urlsplit(clean)
                scheme = parsed.scheme.lower()
                clean = parsed.hostname or ""
                resolved_port = parsed.port if parsed.port else (443 if scheme == "https" else 80)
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

            timeout_sec = 22.0 if scheme == "https" else 2.0
            probe = _probe_fefo_server(clean, resolved_port, timeout=timeout_sec, scheme=scheme)
            if not probe.get("ok"):
                extra = " (Nếu Render Free vừa ngủ, đợi 15–25s rồi bấm Kết nối lại!)" if scheme == "https" else ""
                return {
                    "ok": False,
                    "error": f"Chưa kết nối được tới {_format_base_url(clean, resolved_port, scheme)}.{extra}",
                }
            active_endpoint["host"] = clean
            active_endpoint["port"] = resolved_port
            active_endpoint["scheme"] = scheme
            active_endpoint["member_name"] = str(member_name or "").strip()
            _save_config(clean, resolved_port, scheme, active_endpoint["member_name"])
            win = window_holder.get("win")
            if win is not None:
                win.load_url(_build_client_url(clean, resolved_port, scheme, active_endpoint["member_name"]))
            return {"ok": True}

        def scan_lan(self, port: int) -> dict[str, Any]:
            return _scan_lan_for_server(int(port) if port else DEFAULT_LAN_PORT)

    api = ClientBridgeApi()

    if initial_url is not None:
        window = webview.create_window(
            title="Quản lý Thực phẩm Gia đình — Desktop App",
            url=initial_url,
            js_api=api,
            width=1280,
            height=820,
            min_size=(960, 640),
            background_color="#F8FAFC",
        )
    else:
        cur_display = (
            active_endpoint["host"]
            if active_endpoint["scheme"] == "http"
            else _format_base_url(active_endpoint["host"], active_endpoint["port"], active_endpoint["scheme"])
        )
        window = webview.create_window(
            title="Quản lý Thực phẩm Gia đình — Desktop App",
            html=_setup_page_html(
                cur_display,
                active_endpoint["port"],
                active_endpoint["member_name"],
                "Chưa kết nối được tự động. Hãy bấm Cloud Gia đình hoặc Tìm Server LAN.",
            ),
            js_api=api,
            width=1280,
            height=820,
            min_size=(960, 640),
            background_color="#F1F5F9",
        )

    window_holder["win"] = window

    def switch_to_cloud() -> None:
        active_endpoint["host"] = DEFAULT_CLOUD_HOST
        active_endpoint["port"] = DEFAULT_CLOUD_PORT
        active_endpoint["scheme"] = DEFAULT_CLOUD_SCHEME
        _save_config(
            DEFAULT_CLOUD_HOST,
            DEFAULT_CLOUD_PORT,
            DEFAULT_CLOUD_SCHEME,
            active_endpoint["member_name"],
        )
        window.load_url(
            _build_client_url(
                DEFAULT_CLOUD_HOST,
                DEFAULT_CLOUD_PORT,
                DEFAULT_CLOUD_SCHEME,
                active_endpoint["member_name"],
            )
        )

    def switch_to_local_lan() -> None:
        res = _scan_lan_for_server(DEFAULT_LAN_PORT)
        if res.get("ok"):
            active_endpoint["host"] = res["host"]
            active_endpoint["port"] = res["port"]
            active_endpoint["scheme"] = "http"
            _save_config(res["host"], res["port"], "http", active_endpoint["member_name"])
            window.load_url(_build_client_url(res["host"], res["port"], "http", active_endpoint["member_name"]))
        else:
            open_server_picker()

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
                active_endpoint["member_name"],
                f"Đang kết nối: {_format_base_url(active_endpoint['host'], active_endpoint['port'], active_endpoint['scheme'])}. Bạn có thể đổi Tên thành viên hoặc chuyển Cloud ↔ LAN.",
            )
        )

    def reload_client() -> None:
        window.load_url(
            _build_client_url(
                active_endpoint["host"],
                active_endpoint["port"],
                active_endpoint["scheme"],
                active_endpoint["member_name"],
            )
        )

    def quit_client() -> None:
        window.destroy()

    menu_items = [
        wm.Menu(
            "Kết nối",
            [
                wm.MenuAction("Dùng Cloud Gia đình (Render.com)", switch_to_cloud),
                wm.MenuAction("Tìm & Dùng Server LAN Tại nhà", switch_to_local_lan),
                wm.MenuAction("Đổi Tên thành viên / Cấu hình Server", open_server_picker),
                wm.MenuSeparator(),
                wm.MenuAction("Tải lại ứng dụng", reload_client),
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
