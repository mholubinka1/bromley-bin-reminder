import sys
import time
from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from datetime import datetime
from http.server import ThreadingHTTPServer
from logging import Logger, getLogger
from threading import Lock, Thread

from common.logging import APP_LOGGER_NAME, configure_logging
from common.settings import ApplicationSettings, load_settings
from endpoint import start_endpoint
from latest_collections import LatestCollections
from notify import Channel, build_channels
from reload import ConfigChangePoller
from reminder import CollectionSource, schedule_reminder_runs
from schedule import Scheduler, default_scheduler
from scraper import SeleniumPageSource, WasteworksScraper

logger: Logger = getLogger(APP_LOGGER_NAME)

ENDPOINT_PORT = 8080


def parse_args() -> Namespace:
    parser = ArgumentParser()
    parser.add_argument("--config-file", type=str, required=True)
    args = parser.parse_args()
    return args


def start_endpoint_if_possible(
    latest: LatestCollections, clock: Callable[[], datetime], port: int
) -> ThreadingHTTPServer | None:
    try:
        return start_endpoint(latest, clock, port)
    except OSError:
        logger.exception(
            f"Could not open port {port}: continuing without the collections endpoint."
        )
        return None


def read_page_at_start_up(source: CollectionSource) -> None:
    try:
        source.get_upcoming_collections()
    except Exception:
        logger.exception(
            "Could not read the WasteWorks page at start-up: "
            "the next reminder run will try again."
        )


def start_up(
    scheduler: Scheduler,
    source: CollectionSource,
    channels: list[Channel],
    settings: ApplicationSettings,
    clock: Callable[[], datetime],
    port: int,
    restart_lock: Lock,
) -> ThreadingHTTPServer | None:
    with restart_lock:
        latest = LatestCollections(source, clock)
        server = start_endpoint_if_possible(latest, clock, port)
        schedule_reminder_runs(scheduler, latest, channels, settings, clock)
        # after scheduling: a read that crosses the reminder time must not skip that run
        read_page_at_start_up(latest)
        # send a reminder that fell due during the read before a restart can drop it
        scheduler.run_pending()
    return server


def run_due_reminders(scheduler: Scheduler, restart_lock: Lock) -> None:
    with restart_lock:
        scheduler.run_pending()


def main() -> None:
    configure_logging()
    logger.info("Starting bromley-bin-reminder.")
    try:
        args = parse_args()
        config_file = args.config_file
        settings = load_settings(config_file)

        def current_time() -> datetime:
            return datetime.now(settings.timezone)

        web_scraper = WasteworksScraper(
            SeleniumPageSource(), settings.wasteworks_url, current_time
        )
        logger.info(f"ntfy notifications {'enabled' if settings.ntfy else 'disabled'}.")
        channels = build_channels(settings)
    except Exception:
        logger.exception("Could not load startup configuration.")
        sys.exit(1)

    # Re-exec the interpreter directly: re-running the `uv run` launcher would stack
    # another waiting uv parent process on every reload.
    command = [sys.executable, *sys.argv]
    restart_lock = Lock()
    poller = ConfigChangePoller(
        path=config_file, command=command, restart_lock=restart_lock
    )
    polling_thread = Thread(target=poller.poll, daemon=True)
    polling_thread.start()
    logger.info(f"Monitoring config file {config_file} for changes.")

    try:
        start_up(
            default_scheduler,
            web_scraper,
            channels,
            settings,
            current_time,
            ENDPOINT_PORT,
            restart_lock,
        )
        while True:
            run_due_reminders(default_scheduler, restart_lock)
            time.sleep(1)
    except KeyboardInterrupt:
        poller.stop()
    polling_thread.join()


if __name__ == "__main__":
    main()
