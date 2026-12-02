"""Compatibility entrypoint delegating to Pure Python TCP Socket Server (:9000).

Zero HTTP Server. All networking and framing live in
`server.tcp_socket_server` and `server.packet_protocol`.

Run from `tonghop/` with::

    python server/tcp_server.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from server.tcp_socket_server import (
    HOST,
    HttpRequestError,
    ProtocolRequestError,
    SESSION_BROKER,
    ServiceUnavailableError,
    TCP_PORT as PORT,
    UDP_PORT,
    _dispatch,
    _get_network_info,
    _get_recent_traces,
    _get_runtime_state,
    main,
    serve_forever,
)

__all__ = [
    "HOST",
    "PORT",
    "UDP_PORT",
    "HttpRequestError",
    "ProtocolRequestError",
    "ServiceUnavailableError",
    "SESSION_BROKER",
    "_dispatch",
    "_get_network_info",
    "_get_recent_traces",
    "_get_runtime_state",
    "serve_forever",
    "main",
]

if __name__ == "__main__":
    main()
