import json
import sys
from collections.abc import Callable
from datetime import datetime
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging import Logger, getLogger
from threading import Thread
from typing import Any

from common.logging import APP_LOGGER_NAME
from latest_collections import LatestCollections, Reading

logger: Logger = getLogger(APP_LOGGER_NAME)

COLLECTIONS_PATH = "/collections.json"
CONNECTION_TIMEOUT_SECONDS = 10


def collections_body(reading: Reading, now: datetime) -> bytes:
    collections = reading.next_collection(now)
    next_collection = None
    if collections:
        next_collection = {
            "date": collections[0].next_collection_date.date().isoformat(),
            "bins": [c.service_name for c in collections],
        }
    return json.dumps(
        {
            "fetched_at": reading.fetched_at.isoformat(timespec="seconds"),
            "next": next_collection,
        }
    ).encode()


class CollectionsRequestHandler(BaseHTTPRequestHandler):
    def __init__(
        self,
        latest: LatestCollections,
        clock: Callable[[], datetime],
        *args: Any,
    ) -> None:
        self._latest = latest
        self._clock = clock
        super().__init__(*args)  # handles the request, so it must come last

    def setup(self) -> None:
        self.request.settimeout(CONNECTION_TIMEOUT_SECONDS)
        super().setup()

    def do_GET(self) -> None:
        if self.path.partition("?")[0] != COLLECTIONS_PATH:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        reading = self._latest.reading
        if reading is None:
            self.send_error(HTTPStatus.SERVICE_UNAVAILABLE)
            return
        body = collections_body(reading, self._clock())
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        # escaped, as the client controls the text: it must not write raw codes to the log
        message = (format % args).encode("unicode_escape").decode()
        logger.debug(f"{self.address_string()} {message}")


class CollectionsServer(ThreadingHTTPServer):
    def handle_error(self, request: Any, client_address: Any) -> None:
        error = sys.exception()
        if isinstance(error, OSError):  # the client went away
            logger.debug(f"Request from {client_address[0]} failed: {error!r}")
        else:
            logger.error("Collections endpoint request failed.", exc_info=error)


def start_endpoint(
    latest: LatestCollections, clock: Callable[[], datetime], port: int
) -> ThreadingHTTPServer:
    """Serve on all interfaces in the background; OSError if the port cannot be opened."""
    handler = partial(CollectionsRequestHandler, latest, clock)
    server = CollectionsServer(("", port), handler)
    Thread(target=server.serve_forever, daemon=True).start()
    logger.info(f"Serving {COLLECTIONS_PATH} on port {server.server_port}.")
    return server
