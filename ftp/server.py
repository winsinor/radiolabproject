"""
FTPServer — anonymous pyftpdlib FTP server running in a daemon thread.

The server listens on the configured port and writes all files to root_directory.
When a file upload is complete, on_file_received is called so the photo manager
can be notified.
"""

import logging
import os
import threading
from typing import Callable, Optional

try:
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler
    from pyftpdlib.servers import FTPServer as _FTPServer
except ImportError:
    DummyAuthorizer = None  # allows import on dev machines without pyftpdlib

logger = logging.getLogger("hmi.ftp.server")


class FTPServer:
    def __init__(
        self,
        root_directory: str,
        port: int = 21,
        passive_ports: tuple = (60000, 60100),
        max_connections: int = 10,
        on_file_received: Optional[Callable[[str], None]] = None,
    ):
        self.root_directory = root_directory
        self.port = port
        self.passive_ports = range(passive_ports[0], passive_ports[1] + 1)
        self.max_connections = max_connections
        self.on_file_received = on_file_received
        self._server: Optional[Any] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if DummyAuthorizer is None:
            logger.error("pyftpdlib is not installed — FTP server unavailable")
            return

        os.makedirs(self.root_directory, exist_ok=True)

        authorizer = DummyAuthorizer()
        # Anonymous login with full permissions on the root directory
        authorizer.add_anonymous(self.root_directory, perm="elradfmwMT")

        on_file_received = self.on_file_received

        class _Handler(FTPHandler):
            def on_file_received(self, file):
                logger.info("File received via FTP: %s", file)
                if on_file_received:
                    on_file_received(file)

        _Handler.authorizer = authorizer
        _Handler.passive_ports = self.passive_ports
        # Disable banner to avoid leaking server info
        _Handler.banner = "FTP server ready."

        try:
            self._server = _FTPServer(("0.0.0.0", self.port), _Handler)
        except OSError as exc:
            # WinError 10048 / EADDRINUSE: another process already holds this port.
            logger.error(
                "FTP server failed to bind on port %d: %s\n"
                "  Most likely cause: a previous HMI instance is still running.\n"
                "  Fix: the start_hmi.bat launcher automatically kills the old\n"
                "  process before restarting, so use that instead of running\n"
                "  main.py directly.  Or run:  netstat -ano | findstr \":21\"  to\n"
                "  find the PID holding the port and end it manually.",
                self.port,
                exc,
            )
            raise

        self._server.max_cons = self.max_connections
        self._server.max_cons_per_ip = 5

        self._thread = threading.Thread(
            target=self._server.serve_forever,
            daemon=True,
            name="FTPServer",
        )
        self._thread.start()
        logger.info(
            "FTP server started on port %d, root=%s", self.port, self.root_directory
        )

    def stop(self) -> None:
        if self._server:
            self._server.close_all()
            logger.info("FTP server stopped")


# Type hint workaround (Any used before pyftpdlib import guard)
from typing import Any
