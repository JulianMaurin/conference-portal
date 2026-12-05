"""Tests for ``utils.task_backends.ThreadTaskBackend``."""

from typing import TYPE_CHECKING
from unittest import mock

import pytest
from django.tasks import task, task_backends
from django.tasks.base import TaskResultStatus

from utils.task_backends import ThreadTaskBackend


if TYPE_CHECKING:
    from pytest_django import Settings
    from pytest_django.fixtures import DjangoCaptureOnCommitCallbacks


@task
def _double_value(value: int) -> int:
    """Return twice *value*, used to test Django 6 task backend execution."""
    return value * 2


@pytest.mark.django_db
def test_thread_task_backend_starts_daemon_thread_after_commit(
    settings: Settings,
    django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks,
) -> None:
    """Enqueuing via ThreadTaskBackend schedules a daemon thread on transaction commit."""
    settings.TASKS = {"default": {"BACKEND": "utils.task_backends.ThreadTaskBackend"}}

    with (
        mock.patch("utils.task_backends.threading.Thread") as thread_cls,
        django_capture_on_commit_callbacks(execute=True),
    ):
        result = _double_value.enqueue(21)

    assert result.status == TaskResultStatus.READY
    thread_cls.assert_called_once()
    _, kwargs = thread_cls.call_args
    assert kwargs["daemon"] is True
    thread_cls.return_value.start.assert_called_once_with()


@pytest.mark.django_db
def test_thread_task_backend_executes_and_closes_connections(settings: Settings) -> None:
    """``_run_in_thread`` runs the task body and always releases database connections."""
    settings.TASKS = {"default": {"BACKEND": "utils.task_backends.ThreadTaskBackend"}}
    backend = task_backends["default"]
    assert isinstance(backend, ThreadTaskBackend)

    with mock.patch("utils.task_backends.threading.Thread") as thread_cls:
        result = _double_value.enqueue(21)
    assert thread_cls.called

    with mock.patch("utils.task_backends.connections.close_all") as close_all:
        backend._run_in_thread(result)

    assert result.status == TaskResultStatus.SUCCESSFUL
    assert result.return_value == 42  # noqa: PLR2004
    close_all.assert_called_once_with()
