"""Tests that log lines go to the console when the app cannot write its log files."""

import os
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest
from django.conf import settings

from utils.log_files import fall_back_to_console, log_files_problem


if TYPE_CHECKING:
    from pathlib import Path


pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")


def _config(log_dir: Path) -> dict[str, Any]:
    return {
        "handlers": {
            "console": {"class": "logging.StreamHandler"},
            "auth_file": {
                "class": "logging.handlers.TimedRotatingFileHandler",
                "filename": log_dir / "auth.log",
                "formatter": "json_formatter",
                "level": "INFO",
            },
        },
    }


def test_a_writable_directory_is_fine(tmp_path: Path) -> None:
    """The usual case: the directory is created, and nothing changes."""
    config = _config(tmp_path / "logs")

    fall_back_to_console(config)

    assert config == _config(tmp_path / "logs")
    assert (tmp_path / "logs").is_dir()


def test_a_read_only_directory_switches_files_to_the_console(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The handler keeps its name, formatter and level, so the loggers still find it."""
    tmp_path.chmod(0o500)
    try:
        config = _config(tmp_path)
        fall_back_to_console(config)
    finally:
        tmp_path.chmod(0o700)

    assert config["handlers"]["auth_file"] == {
        "class": "logging.StreamHandler",
        "formatter": "json_formatter",
        "level": "INFO",
    }
    assert "log files disabled" in capsys.readouterr().err


def test_a_read_only_file_in_a_writable_directory_is_found(tmp_path: Path) -> None:
    """A root-owned file left by an older container stops the handler as surely as the directory."""
    (tmp_path / "auth.log").touch(mode=0o400)

    assert log_files_problem(_config(tmp_path)) == f"{tmp_path / 'auth.log'} is not writable"


def test_a_directory_that_cannot_be_created_is_found(tmp_path: Path) -> None:
    """A missing directory under a read-only parent cannot be made, which is the same problem."""
    tmp_path.chmod(0o500)
    try:
        problem = log_files_problem(_config(tmp_path / "logs"))
    finally:
        tmp_path.chmod(0o700)

    assert problem.startswith(f"cannot create {tmp_path / 'logs'}")


def test_the_settings_start_with_a_read_only_logs_directory(tmp_path: Path) -> None:
    """Django's setup, which used to raise here and crash-loop the container, now succeeds."""
    tmp_path.chmod(0o500)
    code = "import django; django.setup(); print('started')"
    env = {
        "PATH": os.environ.get("PATH", ""),
        "DJANGO_READ_VARS_FILE": "false",
        "DJANGO_SETTINGS_MODULE": "event_talks.settings",
        "DJANGO_LOGS_DIR": str(tmp_path),
    }
    try:
        result = subprocess.run(  # noqa: S603  # fixed interpreter and arguments
            [sys.executable, "-c", code],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    finally:
        tmp_path.chmod(0o700)

    assert result.stdout.strip() == "started"
    assert "log files disabled" in result.stderr
