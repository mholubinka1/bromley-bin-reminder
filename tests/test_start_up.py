import logging
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from http.server import HTTPServer

import pytest
from common.settings import parse_settings
from main import start_up
from schedule import Scheduler
from support import (
    FRIDAY_EVENING,
    FakeScraper,
    RecordingChannel,
    a_collection,
    ask,
    yaml_settings,
)

SPARE_PORT = 0


def friday_evening() -> datetime:
    return FRIDAY_EVENING


@contextmanager
def closing(server: HTTPServer | None) -> Iterator[HTTPServer]:
    assert server is not None
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def test_scheduled_reminder_run_updates_the_answer() -> None:
    # Given a started bin reminder, and a page that now shows food waste on Tuesday
    collections = [a_collection("Garden Waste", day=5)]
    scheduler = Scheduler()
    server = start_up(
        scheduler,
        FakeScraper(collections),
        [RecordingChannel("email", [])],
        parse_settings(yaml_settings()),
        friday_evening,
        SPARE_PORT,
    )
    collections[:] = [a_collection("Food Waste", day=6)]

    with closing(server) as endpoint:
        # When the daily reminder run reads the page
        daily, _ = scheduler.get_jobs()
        daily.run()

        # Then the dashboard gets what it read
        assert ask(endpoint).json["next"] == {
            "date": "2026-10-06",
            "bins": ["Food Waste"],
        }


def test_reminders_are_still_scheduled_when_the_port_is_already_in_use(
    app_log: pytest.LogCaptureFixture,
) -> None:
    # Given another program is listening on the endpoint's port
    scheduler = Scheduler()
    with socket.create_server(("", SPARE_PORT)) as other_program:
        port_in_use = other_program.getsockname()[1]

        # When the bin reminder starts
        server = start_up(
            scheduler,
            FakeScraper([]),
            [RecordingChannel("email", [])],
            parse_settings(yaml_settings()),
            friday_evening,
            port_in_use,
        )

    # Then the error is logged and the daily and weekly runs are scheduled without it
    assert server is None
    errors = [r.getMessage() for r in app_log.records if r.levelno == logging.ERROR]
    assert errors == [
        f"Could not open port {port_in_use}: continuing without the collections endpoint."
    ]
    assert len(scheduler.get_jobs()) == 2
