import json
import os
import subprocess
from pathlib import Path

import pytest

WAIT_SCRIPT = (
    Path(__file__).resolve().parent.parent
    / ".github"
    / "scripts"
    / "wait-for-older-main-runs.sh"
)
OWN_RUN_ID = 500

# Replays one scripted answer per call: <n>.json is printed, <n>.fail makes the call
# fail. Calls past the last scripted answer repeat it.
FAKE_GH = """#!/usr/bin/env bash
dir="$(dirname "$0")/answers"
count=$(( $(cat "$dir/calls" 2>/dev/null || echo 0) + 1 ))
echo "$count" > "$dir/calls"
last=$(ls "$dir" | grep -E '^[0-9]+\\.' | sort -n | tail -1 | cut -d. -f1)
n=$(( count > last ? last : count ))
if [ -e "$dir/$n.fail" ]; then echo "HTTP 502" >&2; exit 1; fi
cat "$dir/$n.json"
"""

# A clock that starts at 0 and moves on one second each time it is read. The script reads
# it once for its deadline and once after each unclear check, so a limit of N seconds is
# reached on exactly the Nth check.
FAKE_DATE = """#!/usr/bin/env bash
file="$(dirname "$0")/clock"
now=$(cat "$file" 2>/dev/null || echo 0)
echo $(( now + 1 )) > "$file"
echo "$now"
"""


def install(bin_dir: Path, name: str, script: str) -> None:
    command = bin_dir / name
    command.write_text(script)
    command.chmod(0o755)


def run(run_id: int, status: str) -> dict[str, object]:
    return {"id": run_id, "status": status}


def runs_answer(*runs: dict[str, object]) -> str:
    return json.dumps({"workflow_runs": list(runs)})


class FakeGitHub:
    def __init__(self, bin_dir: Path) -> None:
        self.answers = bin_dir / "answers"
        self.answers.mkdir(parents=True)
        install(bin_dir, "gh", FAKE_GH)
        install(bin_dir, "date", FAKE_DATE)
        self.bin_dir = bin_dir
        self._next = 1

    def answers_with(self, body: str) -> None:
        (self.answers / f"{self._next}.json").write_text(body)
        self._next += 1

    def fails(self) -> None:
        (self.answers / f"{self._next}.fail").write_text("")
        self._next += 1

    @property
    def calls(self) -> int:
        return int((self.answers / "calls").read_text())


@pytest.fixture
def github(tmp_path: Path) -> FakeGitHub:
    return FakeGitHub(tmp_path / "bin")


def wait_for_older_main_runs(
    github: FakeGitHub, limit_seconds: str = "5"
) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": f"{github.bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_REPOSITORY": "owner/repo",
        "GITHUB_RUN_ID": str(OWN_RUN_ID),
        "POLL_SECONDS": "0.1",
        "LIMIT_SECONDS": limit_seconds,
    }
    return subprocess.run(
        ["bash", str(WAIT_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_a_main_run_with_no_older_unfinished_run_is_clear_at_once(
    github: FakeGitHub,
) -> None:
    # Given no older main run is unfinished
    github.answers_with(runs_answer(run(OWN_RUN_ID, "in_progress")))

    # When the wait script runs
    result = wait_for_older_main_runs(github)

    # Then it exits 0 after a single check
    assert result.returncode == 0
    assert github.calls == 1


def test_a_main_run_waits_until_an_older_main_run_finishes(
    github: FakeGitHub,
) -> None:
    # Given an older main run that is still in progress for two polls
    github.answers_with(runs_answer(run(OWN_RUN_ID, "in_progress"), run(499, "queued")))
    github.answers_with(
        runs_answer(run(OWN_RUN_ID, "in_progress"), run(499, "in_progress"))
    )
    github.answers_with(
        runs_answer(run(OWN_RUN_ID, "in_progress"), run(499, "completed"))
    )

    # When the wait script runs
    result = wait_for_older_main_runs(github)

    # Then it exits 0 only after the poll that sees the older run finished
    assert result.returncode == 0
    assert github.calls == 3


def test_a_main_run_ignores_newer_runs_and_finished_older_runs(
    github: FakeGitHub,
) -> None:
    # Given a newer main run in progress and an older main run that has completed
    github.answers_with(
        runs_answer(
            run(501, "in_progress"),
            run(OWN_RUN_ID, "in_progress"),
            run(499, "completed"),
        )
    )

    # When the wait script runs
    result = wait_for_older_main_runs(github)

    # Then it is clear after a single check
    assert result.returncode == 0
    assert github.calls == 1


def test_a_failed_check_is_retried_rather_than_treated_as_clear(
    github: FakeGitHub,
) -> None:
    # Given the first check fails and an older run is still going on the second
    github.fails()
    github.answers_with(runs_answer(run(OWN_RUN_ID, "in_progress"), run(499, "queued")))
    github.answers_with(
        runs_answer(run(OWN_RUN_ID, "in_progress"), run(499, "completed"))
    )

    # When the wait script runs
    result = wait_for_older_main_runs(github)

    # Then it keeps polling until the older run has finished
    assert result.returncode == 0
    assert github.calls == 3


def test_an_empty_answer_is_retried_rather_than_treated_as_clear(
    github: FakeGitHub,
) -> None:
    # Given the first check returns an empty answer
    github.answers_with("")
    github.answers_with(runs_answer(run(OWN_RUN_ID, "in_progress")))

    # When the wait script runs
    result = wait_for_older_main_runs(github)

    # Then it checks again before treating the run as clear
    assert result.returncode == 0
    assert github.calls == 2


def test_a_main_run_gives_up_and_names_the_runs_it_waited_for_at_the_limit(
    github: FakeGitHub,
) -> None:
    # Given two older main runs that never finish
    github.answers_with(
        runs_answer(
            run(OWN_RUN_ID, "in_progress"),
            run(499, "in_progress"),
            run(498, "queued"),
        )
    )

    # When the wait script reaches its limit
    result = wait_for_older_main_runs(github, limit_seconds="1")

    # Then it exits 1 with an error naming both runs, so nothing is pushed
    assert result.returncode == 1
    assert github.calls == 1
    assert "::error::" in result.stdout
    assert "499" in result.stdout
    assert "498" in result.stdout


def test_a_check_that_stops_succeeding_is_named_as_the_cause_at_the_limit(
    github: FakeGitHub,
) -> None:
    # Given an older main run is seen once, then every check fails
    github.answers_with(runs_answer(run(OWN_RUN_ID, "in_progress"), run(499, "queued")))
    github.fails()

    # When the wait script reaches its limit on the second, failing check
    result = wait_for_older_main_runs(github, limit_seconds="2")

    # Then it exits 1 and blames the failing check, not the run it last saw
    assert result.returncode == 1
    assert github.calls == 2
    assert "::error::" in result.stdout
    assert "did not succeed" in result.stdout
    assert "499" not in result.stdout
