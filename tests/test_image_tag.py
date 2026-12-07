import subprocess
from pathlib import Path

import pytest

IMAGE_TAG_SCRIPT = (
    Path(__file__).resolve().parent.parent / ".github" / "scripts" / "image-tag.sh"
)


def image_tag_for(branch: str) -> str:
    result = subprocess.run(
        ["bash", str(IMAGE_TAG_SCRIPT), branch],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_a_push_to_main_publishes_latest() -> None:
    # Given a push to main
    # When the image tag script runs
    # Then it prints latest
    assert image_tag_for("main") == "latest"


def test_a_push_to_a_dependabot_branch_publishes_dependabot() -> None:
    # Given a push to a branch Dependabot created
    # When the image tag script runs
    # Then it prints dependabot
    assert image_tag_for("dependabot/uv/filelock-4.3.0") == "dependabot"


@pytest.mark.parametrize(
    "branch",
    ["chore/hosted-arm-runner", "main-fix", "feature/dependabot-config"],
)
def test_a_push_to_any_other_branch_publishes_dev(branch: str) -> None:
    # Given a push to a branch that is neither main nor created by Dependabot
    # When the image tag script runs
    # Then it prints dev
    assert image_tag_for(branch) == "dev"
