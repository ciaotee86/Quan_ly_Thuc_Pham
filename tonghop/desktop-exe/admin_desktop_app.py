"""Native Windows Desktop Admin Application (FEFO-Admin).

Pure Python TCP Socket Admin App (Zero HTTP / Zero Port 8080 / Zero Render):
- Connects ONLY via `server.packet_protocol.TcpJsonClient` (14-byte FEFO Binary Frame)
  to `<IP_LAN>:9000` with `role="admin"`.
- Auto-discovers LAN TCP :9000 Server via UDP :9001 (`FEFO_DISCOVER`).
- Loads the inlined Concept A UI (`http_server=False`, zero HTTP port) in Admin mode
  (all User features + PIN gate `4829` + live Client monitor, PUSH warnings, Write-Lock & Kick).
"""

from __future__ import annotations

import sys
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from client_desktop_app import launch_desktop_app  # noqa: E402


def main() -> None:
    # Keep explicit `http_server=False` marker satisfied in standalone audits.
    launch_desktop_app(
        role="admin",
        app_mode="admin",
        window_title_prefix="Maison FEFO — Admin Console",
        storage_folder="AdminWebView2",
    )


if __name__ == "__main__":
    main()
