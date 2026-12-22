import logging
import socket
from datetime import timedelta
from threading import Lock

import pytest
from collection import WasteCollection
from common.settings import parse_settings
from main import start_up
from schedule import Scheduler
from subscription import GardenWasteSubscription
from support import (
    FRIDAY_EVENING,
    SPARE_PORT,
    FailingScraper,
    FakeScraper,
    RecordingChannel,
    a_collection,
    ask,
    closing,
    friday_evening,
    yaml_settings,
)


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
        Lock(),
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
            Lock(),
        )

    # Then the error is logged and the daily and weekly runs are scheduled without it
    assert server is None
    errors = [r.getMessage() for r in app_log.records if r.levelno == logging.ERROR]
    assert errors == [
        f"Could not open port {port_in_use}: continuing without the collections endpoint."
    ]
    assert len(scheduler.get_jobs()) == 2


def test_dashboard_has_an_answer_once_the_bin_reminder_has_started() -> None:
    # Given food waste is collected tomorrow
    sent: list[str] = []
    channel = RecordingChannel("email", sent)

    # When the bin reminder starts, and no reminder run has happened
    server = start_up(
        Scheduler(),
        FakeScraper([a_collection("Food Waste", day=3)]),
        [channel],
        parse_settings(yaml_settings()),
        friday_evening,
        SPARE_PORT,
        Lock(),
    )

    # Then the dashboard gets the next collection, and nothing has been sent
    with closing(server) as endpoint:
        assert ask(endpoint).json["next"] == {
            "date": "2026-10-03",
            "bins": ["Food Waste"],
        }
    assert sent == []
    assert channel.renewals == []


def test_reminder_runs_are_scheduled_before_the_page_is_read() -> None:
    # Given a page whose read notes how many runs are scheduled at that moment
    scheduler = Scheduler()
    runs_scheduled_at_read: list[int] = []

    class SchedulerWatchingScraper(FakeScraper):
        def get_upcoming_collections(self) -> list[WasteCollection]:
            runs_scheduled_at_read.append(len(scheduler.get_jobs()))
            return super().get_upcoming_collections()

    # When the bin reminder starts
    server = start_up(
        scheduler,
        SchedulerWatchingScraper([]),
        [RecordingChannel("email", [])],
        parse_settings(yaml_settings()),
        friday_evening,
        SPARE_PORT,
        Lock(),
    )

    # Then the page is read once, with the daily and weekly runs already scheduled
    with closing(server):
        assert runs_scheduled_at_read == [2]


def test_reminders_are_still_scheduled_when_the_page_cannot_be_read_at_start_up(
    app_log: pytest.LogCaptureFixture,
) -> None:
    # Given a WasteWorks page that cannot be read
    scheduler = Scheduler()

    # When the bin reminder starts
    server = start_up(
        scheduler,
        FailingScraper(),
        [RecordingChannel("email", [])],
        parse_settings(yaml_settings()),
        friday_evening,
        SPARE_PORT,
        Lock(),
    )

    # Then the error is logged, the runs are scheduled and the dashboard is told to wait
    with closing(server) as endpoint:
        assert ask(endpoint).status == 503
    errors = [r.getMessage() for r in app_log.records if r.levelno == logging.ERROR]
    assert errors == [
        (
            "Could not read the WasteWorks page at start-up: "
            "the next reminder run will try again."
        )
    ]
    assert len(scheduler.get_jobs()) == 2


def test_weekly_run_still_sends_the_garden_waste_renewal_notice() -> None:
    # Given a started bin reminder, and a Garden Waste subscription due for renewal
    subscription = GardenWasteSubscription(
        renewal_date=FRIDAY_EVENING + timedelta(days=7),
        subscription_text="£80.00 per year (1 bin)",
    )
    channel = RecordingChannel("email", [])
    scheduler = Scheduler()
    server = start_up(
        scheduler,
        FakeScraper([], subscription),
        [channel],
        parse_settings(yaml_settings()),
        friday_evening,
        SPARE_PORT,
        Lock(),
    )

    # When the weekly reminder run happens
    with closing(server):
        _, weekly = scheduler.get_jobs()
        weekly.run()

    # Then the renewal notice is sent
    assert channel.renewals == [(subscription, FRIDAY_EVENING)]
