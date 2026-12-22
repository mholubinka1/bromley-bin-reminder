import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import main
import pytest
import yaml
from schedule import default_scheduler
from support import a_wasteworks_page, yaml_settings

LONG_ENOUGH_TO_RESTART_SECONDS = 0.5
START_UP_READ = 1
REMINDER_RUN_READ = 2


@pytest.mark.parametrize("read_in_progress", [START_UP_READ, REMINDER_RUN_READ])
def test_config_change_while_the_app_reads_the_page_restarts_it_after_the_read(
    read_in_progress: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given the app, whose config file changes while it reads the page: at start-up, or
    # in the daily reminder run that follows
    config_file = tmp_path / "config.yml"
    config_file.write_text(yaml.safe_dump(yaml_settings()))
    events: list[str] = []
    restarted = threading.Event()

    class PageReadDuringConfigChange:
        reads = 0

        def render(self, url: str) -> str:
            self.reads += 1
            if self.reads == read_in_progress:
                os.utime(config_file, (1, config_file.stat().st_mtime + 10))
                restarted.wait(LONG_ENOUGH_TO_RESTART_SECONDS)
                events.append("read finished")
            return a_wasteworks_page()

    def record_restart(file: str, args: list[str]) -> None:
        events.append("restarted")
        restarted.set()

    sleep = time.sleep
    app_thread = threading.current_thread()
    passes = iter(range(500))

    def short_sleep(seconds: float) -> None:
        sleep(0.01)
        if threading.current_thread() is app_thread:
            if restarted.is_set() or next(passes, None) is None:
                raise KeyboardInterrupt
            if page.reads == START_UP_READ:
                default_scheduler.get_jobs()[0].next_run = datetime(2020, 1, 1)

    page = PageReadDuringConfigChange()
    monkeypatch.setattr(sys, "argv", ["main.py", "--config-file", str(config_file)])
    monkeypatch.setattr(main, "configure_logging", lambda: None)
    monkeypatch.setattr(main, "SeleniumPageSource", lambda: page)
    monkeypatch.setattr(main, "ENDPOINT_PORT", 0)
    monkeypatch.setattr(os, "execvp", record_restart)
    monkeypatch.setattr(time, "sleep", short_sleep)

    # When the app runs until it is restarted
    try:
        main.main()
    finally:
        default_scheduler.clear()

    # Then it restarts only once that read has finished
    assert events == ["read finished", "restarted"]
