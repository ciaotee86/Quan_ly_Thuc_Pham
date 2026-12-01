"""Native Windows Desktop Server Application (FEFO-Server.exe).

Embeds the pure Python TCP Socket Server (port 8080, SQLite 3NF) and hosts the
Server Console UI (/server) inside a native Windows Edge WebView2 window
(no browser address bar, no browser tabs, no black CMD window).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import webview
import webview.menu as wm

PORT = 8080
CLOUD_SERVER_CONSOLE_URL = "https://fefo-quan-ly-thuc-pham.onrender.com/server?mode=server"


def _resolve_runtime_paths() -> tuple[Path, Path, Path, Path, Path | None]:
    """Locate live workspace files if running inside the repo, else portable standalone resources."""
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
        apk_path = apk_cand if apk_cand.is_file() else (bundle_dir / "FEFO-Mobile.apk" if (bundle_dir / "FEFO-Mobile.apk").is_file() else None)
    else:
        data_dir = exe_dir / "fefo_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        db_path = data_dir / "food_management.db"
        schema_path = bundle_dir / "database" / "schema.sql"
        seed_path = bundle_dir / "database" / "seed_data.sql"
        static_root = bundle_dir / "client"
        apk_cand = bundle_dir / "FEFO-Mobile.apk"
        apk_path = apk_cand if apk_cand.is_file() else None

    return db_path, schema_path, seed_path, static_root, apk_path


def _is_port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _find_sibling_client_exe() -> Path | None:
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    for cand in (base / "FEFO-Client.exe", base.parent / "desktop-exe" / "FEFO-Client.exe"):
        if cand.is_file():
            return cand
    return None


def main() -> None:
    db_path, schema_path, seed_path, static_root, apk_path = _resolve_runtime_paths()

    os.environ["FEFO_DB_PATH"] = str(db_path)
    os.environ["FEFO_SCHEMA_PATH"] = str(schema_path)
    os.environ["FEFO_SEED_PATH"] = str(seed_path)
    os.environ["FEFO_STATIC_ROOT"] = str(static_root)
    if apk_path is not None:
        os.environ["FEFO_APK_PATH"] = str(apk_path)

    if not getattr(sys, "frozen", False):
        repo_root = str(Path(__file__).resolve().parent.parent)
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)

    owns_server = False
    if not _is_port_open("127.0.0.1", PORT):
        import server.tcp_server as tcp_server

        owns_server = True
        server_thread = threading.Thread(
            target=tcp_server.serve_forever,
            kwargs={"host": "0.0.0.0", "port": PORT},
            name="fefo-tcp-server",
            daemon=True,
        )
        server_thread.start()

        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if _is_port_open("127.0.0.1", PORT, timeout=0.25):
                break
            time.sleep(0.15)

    storage_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "FEFO_Desktop" / "ServerWebView2"
    storage_dir.mkdir(parents=True, exist_ok=True)

    window = webview.create_window(
        title="Quản lý Thực phẩm FEFO — Desktop Server Console (TCP :8080)",
        url=f"http://127.0.0.1:{PORT}/server?mode=server",
        width=1340,
        height=850,
        min_size=(1024, 680),
        background_color="#F8FAFC",
    )

    def open_desktop_client() -> None:
        client_exe = _find_sibling_client_exe()
        if client_exe is not None:
            subprocess.Popen([str(client_exe)], close_fds=True)
        else:
            webview.create_window(
                title="Quản lý Thực phẩm FEFO — Desktop Client",
                url=f"http://127.0.0.1:{PORT}/?mode=client&device={socket.gethostname()}+(Desktop+App+.EXE)",
                width=1280,
                height=820,
                min_size=(960, 640),
            )

    def open_cloud_console() -> None:
        window.load_url(CLOUD_SERVER_CONSOLE_URL)

    def open_local_console() -> None:
        window.load_url(f"http://127.0.0.1:{PORT}/server?mode=server")

    def quit_server() -> None:
        window.destroy()

    menu_items = [
        wm.Menu(
            "Hệ thống",
            [
                wm.MenuAction("Quản trị Cloud Server (Render.com + Turso)", open_cloud_console),
                wm.MenuAction("Quản trị Server Cục bộ (Local LAN :8080)", open_local_console),
                wm.MenuSeparator(),
                wm.MenuAction("Mở ứng dụng Desktop Client (FEFO-Client.exe)", open_desktop_client),
                wm.MenuAction("Tắt Server & Thoát", quit_server),
            ],
        ),
    ]

    try:
        webview.start(
            gui="edgechromium",
            menu=menu_items,
            private_mode=False,
            storage_path=str(storage_dir),
        )
    finally:
        if owns_server:
            try:
                from server.database import db_manager

                db_manager.close()
            except Exception:
                pass
            os._exit(0)


if __name__ == "__main__":
    main()
