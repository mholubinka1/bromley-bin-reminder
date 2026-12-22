import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from threading import Event, Lock, Thread

import pytest
from collection import WasteCollection
from common.settings import parse_settings
from main import run_due_reminders, start_up
from reload import ConfigChangePoller
from reminder import schedule_reminder_runs
from schedule import Scheduler
from support import (
    FRIDAY_EVENING,
    FakeScraper,
    RecordingChannel,
    a_collection,
    yaml_settings,
)

SPARE_PORT = 0
LONG_ENOUGH_TO_RESTART_SECONDS = 0.5
LONG_AGO = datetime(2020, 1, 1)


class WatchedConfig:
    """A config file watched by a running poller whose restart is only recorded."""

    def __init__(
        self,
        path: Path,
        restart_lock: Lock,
        events: list[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        path.write_text("a: 1")
        self._path = path
        self._restarted = Event()
        poller = ConfigChangePoller(str(path), ["app"], restart_lock)

        def record_restart(file: str, args: list[str]) -> None:
            events.append("restarted")
            poller.stop()
            self._restarted.set()

        sleep = time.sleep
        monkeypatch.setattr(os, "execvp", record_restart)
        monkeypatch.setattr(time, "sleep", lambda seconds: sleep(0.01))
        Thread(target=poller.poll, daemon=True).start()

    def change(self) -> None:
        os.utime(self._path, (1, self._path.stat().st_mtime + 10))

    def wait_for_restart(self, seconds: float = 5) -> bool:
        return self._restarted.wait(seconds)


class InterruptedScraper(FakeScraper):
    """A scraper during whose first read something else happens."""

    def __init__(
        self, collections: list[WasteCollection], interruption: Callable[[], None]
    ) -> None:
        super().__init__(collections)
        self._interruption: Callable[[], None] | None = interruption

    def get_upcoming_collections(self) -> list[WasteCollection]:
        if self._interruption is not None:
            interruption, self._interruption = self._interruption, None
            interruption()
        return super().get_upcoming_collections()


def make_daily_run_due(scheduler: Scheduler) -> None:
    daily, _ = scheduler.get_jobs()
    daily.next_run = LONG_AGO


def test_config_change_during_start_up_waits_for_the_read_and_an_overdue_reminder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given food waste is collected tomorrow, and while the page is read at start-up the
    # daily reminder falls due and the config file changes
    events: list[str] = []
    restart_lock = Lock()
    config = WatchedConfig(tmp_path / "config.yml", restart_lock, events, monkeypatch)
    scheduler = Scheduler()

    def reminder_falls_due_and_config_changes() -> None:
        make_daily_run_due(scheduler)
        config.change()
        config.wait_for_restart(LONG_ENOUGH_TO_RESTART_SECONDS)
        events.append("read")

    # When the bin reminder starts
    server = start_up(
        scheduler,
        InterruptedScraper(
            [a_collection("Food Waste", day=3)], reminder_falls_due_and_config_changes
        ),
        [RecordingChannel("reminder sent", events)],
        parse_settings(yaml_settings()),
        lambda: FRIDAY_EVENING,
        SPARE_PORT,
        restart_lock,
    )
    assert server is not None
    server.shutdown()
    server.server_close()

    # Then it restarts only after the read has finished and the reminder has been sent
    assert config.wait_for_restart()
    assert events == ["read", "reminder sent", "restarted"]


def test_config_change_during_a_reminder_run_waits_for_the_reminder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given a started bin reminder whose daily run is due, with food waste tomorrow
    events: list[str] = []
    restart_lock = Lock()
    config = WatchedConfig(tmp_path / "config.yml", restart_lock, events, monkeypatch)
    scheduler = Scheduler()

    def config_changes() -> None:
        config.change()
        config.wait_for_restart(LONG_ENOUGH_TO_RESTART_SECONDS)
        events.append("read")

    schedule_reminder_runs(
        scheduler,
        InterruptedScraper([a_collection("Food Waste", day=3)], config_changes),
        [RecordingChannel("reminder sent", events)],
        parse_settings(yaml_settings()),
        lambda: FRIDAY_EVENING,
    )
    make_daily_run_due(scheduler)

    # When the config file changes while the due run is reading the page
    run_due_reminders(scheduler, restart_lock)

    # Then it restarts only after the reminder has been sent
    assert config.wait_for_restart()
    assert events == ["read", "reminder sent", "restarted"]
