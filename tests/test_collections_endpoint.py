import logging
import socket
import struct
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from http.server import HTTPServer

import pytest
from collection import WasteCollection
from common.logging import APP_LOGGER_NAME
from endpoint import start_endpoint
from latest_collections import LatestCollections
from support import (
    FRIDAY_EVENING,
    LONDON,
    SPARE_PORT,
    FakeScraper,
    a_collection,
    ask,
    closing,
    friday_evening,
)


def an_endpoint(
    latest: LatestCollections, clock: Callable[[], datetime]
) -> AbstractContextManager[HTTPServer]:
    return closing(start_endpoint(latest, clock, SPARE_PORT))


def test_dashboard_gets_every_service_collected_on_the_next_date() -> None:
    # Given a read on Friday with two services collected on Tuesday and one on Thursday
    latest = LatestCollections(
        FakeScraper(
            [
                a_collection("Mixed Recycling (Cans, Plastics & Glass)", day=6),
                a_collection("Garden Waste", day=8),
                a_collection("Food Waste", day=6),
            ]
        ),
        friday_evening,
    )
    latest.get_upcoming_collections()

    # When the dashboard asks for the next collection
    with an_endpoint(latest, friday_evening) as server:
        answer = ask(server)

    # Then it gets Tuesday's services in the page's order, when they were read, and no more
    assert answer.status == 200
    assert answer.content_type == "application/json"
    assert answer.json == {
        "fetched_at": "2026-10-02T18:00:00+01:00",
        "next": {
            "date": "2026-10-06",
            "bins": ["Mixed Recycling (Cans, Plastics & Glass)", "Food Waste"],
        },
    }


def test_todays_collection_is_still_next_but_yesterdays_is_not() -> None:
    # Given a read late on Friday with collections dated yesterday, today and tomorrow
    def clock() -> datetime:
        return datetime(2026, 10, 2, 23, 59, tzinfo=LONDON)

    latest = LatestCollections(
        FakeScraper(
            [
                a_collection("Garden Waste", day=1),
                a_collection("Food Waste", day=2),
                a_collection("Paper & Cardboard", day=3),
            ]
        ),
        clock,
    )
    latest.get_upcoming_collections()

    # When the dashboard asks for the next collection
    with an_endpoint(latest, clock) as server:
        answer = ask(server)

    # Then it is today's
    assert answer.json["next"] == {"date": "2026-10-02", "bins": ["Food Waste"]}


def test_next_collection_moves_on_when_its_date_passes_without_a_new_read() -> None:
    # Given a read on Friday with collections on Saturday and Tuesday
    time_now = {"now": FRIDAY_EVENING}

    def clock() -> datetime:
        return time_now["now"]

    latest = LatestCollections(
        FakeScraper([a_collection("Food Waste", day=3), a_collection("Refuse", day=6)]),
        clock,
    )
    latest.get_upcoming_collections()

    with an_endpoint(latest, clock) as server:
        on_friday = ask(server)

        # When Sunday comes and the page has not been read again
        time_now["now"] = datetime(2026, 10, 4, 0, 0, tzinfo=LONDON)
        on_sunday = ask(server)

    # Then the next collection is Tuesday's, still from Friday's read
    assert on_friday.json["next"] == {"date": "2026-10-03", "bins": ["Food Waste"]}
    assert on_sunday.json["next"] == {"date": "2026-10-06", "bins": ["Refuse"]}
    assert on_sunday.json["fetched_at"] == on_friday.json["fetched_at"]


def test_dashboard_gets_an_error_when_the_page_has_not_been_read() -> None:
    # Given a bin reminder that has not read the page yet
    latest = LatestCollections(
        FakeScraper([a_collection("Food Waste")]), friday_evening
    )

    # When the dashboard asks for the next collection
    with an_endpoint(latest, friday_evening) as server:
        answer = ask(server)

    # Then it is told the answer is not available
    assert answer.status == 503


@pytest.mark.parametrize("days", [[], [1]])
def test_next_is_null_when_nothing_is_collected_today_or_later(days: list[int]) -> None:
    # Given a read on Friday 2nd that found no collection dated today or later
    latest = LatestCollections(
        FakeScraper([a_collection("Food Waste", day=day) for day in days]),
        friday_evening,
    )
    latest.get_upcoming_collections()

    # When the dashboard asks for the next collection
    with an_endpoint(latest, friday_evening) as server:
        answer = ask(server)

    # Then the read is reported, with no next collection
    assert answer.status == 200
    assert answer.json == {"fetched_at": "2026-10-02T18:00:00+01:00", "next": None}


def test_any_other_path_is_not_found() -> None:
    # Given an endpoint whose page has been read
    latest = LatestCollections(
        FakeScraper([a_collection("Food Waste")]), friday_evening
    )
    latest.get_upcoming_collections()

    # When another path is asked for
    with an_endpoint(latest, friday_evening) as server:
        answer = ask(server, "/")

    # Then there is nothing there
    assert answer.status == 404


def test_failed_read_leaves_the_earlier_answer_in_place() -> None:
    # Given a good read on Friday, then a page that cannot be read on Saturday
    time_now = {"now": FRIDAY_EVENING}

    class ScraperThatFailsOnSaturday(FakeScraper):
        def get_upcoming_collections(self) -> list[WasteCollection]:
            if time_now["now"] > FRIDAY_EVENING:
                raise RuntimeError("WasteWorks page could not be rendered")
            return super().get_upcoming_collections()

    def clock() -> datetime:
        return time_now["now"]

    latest = LatestCollections(
        ScraperThatFailsOnSaturday([a_collection("Food Waste", day=6)]), clock
    )
    latest.get_upcoming_collections()
    time_now["now"] = datetime(2026, 10, 3, 18, 0, tzinfo=LONDON)

    # When Saturday's read fails and the dashboard asks for the next collection
    with pytest.raises(RuntimeError):
        latest.get_upcoming_collections()
    with an_endpoint(latest, clock) as server:
        answer = ask(server)

    # Then it still gets Friday's answer, dated Friday
    assert answer.json == {
        "fetched_at": "2026-10-02T18:00:00+01:00",
        "next": {"date": "2026-10-06", "bins": ["Food Waste"]},
    }


def test_a_query_string_does_not_change_the_answer() -> None:
    # Given an endpoint whose page has been read
    latest = LatestCollections(
        FakeScraper([a_collection("Food Waste")]), friday_evening
    )
    latest.get_upcoming_collections()

    # When the dashboard adds a query string to avoid a cached answer
    with an_endpoint(latest, friday_evening) as server:
        answer = ask(server, "/collections.json?t=1")

    # Then it still gets the next collection
    assert answer.status == 200


def test_control_characters_in_a_request_do_not_reach_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given a running endpoint, with requests logged at debug level
    caplog.set_level(logging.DEBUG, logger=APP_LOGGER_NAME)

    latest = LatestCollections(FakeScraper([]), friday_evening)

    # When a client puts a terminal escape sequence in its request
    with (
        an_endpoint(latest, friday_evening) as server,
        socket.create_connection(("127.0.0.1", server.server_port)) as client,
    ):
        client.sendall(b"GET /\x1b[2J HTTP/1.0\r\n\r\n")
        while client.recv(1024):
            pass

    # Then the request is logged with the escape sequence made harmless
    messages = [r.getMessage() for r in caplog.records]
    assert any("[2J" in message for message in messages)
    assert not any("\x1b" in message for message in messages)


def test_client_that_drops_its_connection_leaves_nothing_on_stderr(
    capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    # Given a running endpoint
    caplog.set_level(logging.DEBUG, logger=APP_LOGGER_NAME)

    latest = LatestCollections(FakeScraper([]), friday_evening)

    with an_endpoint(latest, friday_evening) as server:
        caplog.clear()

        # When a client resets its connection part way through a request
        with socket.create_connection(("127.0.0.1", server.server_port)) as client:
            client.sendall(b"GET /collections.json HTTP/1.0\r\n")
            reset_on_close = struct.pack("ii", 1, 0)
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, reset_on_close)
        deadline = time.monotonic() + 5
        while not caplog.records and time.monotonic() < deadline:
            time.sleep(0.01)

    # Then it is noted in the application log at debug level, and not on stderr
    assert [r.levelno for r in caplog.records] == [logging.DEBUG]
    assert capfd.readouterr().err == ""


def test_fault_in_the_endpoint_is_logged_as_an_error(
    app_log: pytest.LogCaptureFixture,
) -> None:
    # Given an endpoint that fails when it works out the answer
    def broken_clock() -> datetime:
        raise RuntimeError("no time")

    latest = LatestCollections(FakeScraper([]), friday_evening)
    latest.get_upcoming_collections()

    # When the dashboard asks for the next collection
    with an_endpoint(latest, broken_clock) as server, pytest.raises(OSError):
        ask(server)

    # Then the fault is logged as an error, with its traceback
    [error] = [r for r in app_log.records if r.levelno == logging.ERROR]
    assert error.exc_info is not None


def test_client_that_says_nothing_is_disconnected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given an endpoint that waits only a moment for a request
    monkeypatch.setattr("endpoint.CONNECTION_TIMEOUT_SECONDS", 0.1)
    latest = LatestCollections(FakeScraper([]), friday_evening)

    # When a client connects and says nothing
    with (
        an_endpoint(latest, friday_evening) as server,
        socket.create_connection(("127.0.0.1", server.server_port), 5) as client,
    ):
        received = client.recv(1)

    # Then the endpoint hangs up, instead of holding a thread for ever
    assert received == b""


def test_answer_is_dated_when_the_read_finished_not_when_it_started() -> None:
    # Given a read that starts at 18:00 on Friday and takes five minutes
    time_now = {"now": FRIDAY_EVENING}

    class SlowScraper(FakeScraper):
        def get_upcoming_collections(self) -> list[WasteCollection]:
            time_now["now"] += timedelta(minutes=5)
            return super().get_upcoming_collections()

    def clock() -> datetime:
        return time_now["now"]

    latest = LatestCollections(SlowScraper([]), clock)
    latest.get_upcoming_collections()

    # When the dashboard asks for the next collection
    with an_endpoint(latest, clock) as server:
        answer = ask(server)

    # Then the answer is dated 18:05
    assert answer.json["fetched_at"] == "2026-10-02T18:05:00+01:00"
