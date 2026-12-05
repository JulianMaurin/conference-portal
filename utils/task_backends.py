"""
Lightweight Django 6 ``django.tasks`` backend that runs tasks in daemon threads after commit.

Django 6 core ships ``ImmediateBackend`` and ``DummyBackend`` without a durable worker process. This
backend preserves the project's zero-extra-process deployment footprint while adopting the standard
``@task`` / ``TASKS`` interface so a durable DB or Redis backend can later be swapped in via
settings alone.
"""

import threading
from typing import Any

from django.db import connections, transaction
from django.tasks.backends.immediate import ImmediateBackend
from django.tasks.base import Task, TaskResult, TaskResultStatus
from django.utils.crypto import get_random_string


class ThreadTaskBackend(ImmediateBackend):
    """Execute enqueued Django tasks in a daemon thread once the current transaction commits."""

    def _run_in_thread(self, task_result: TaskResult[Any, Any]) -> None:
        """Execute *task_result* on a worker thread and release its database connections."""
        try:
            super()._execute_task(task_result)  # type: ignore[misc]
        finally:
            connections.close_all()

    def enqueue(
        self,
        task: Task[Any, Any],
        args: Any,
        kwargs: Any,
    ) -> TaskResult[Any, Any]:
        """Validate *task* and schedule its execution on a daemon thread after commit."""
        self.validate_task(task)
        task_result: TaskResult[Any, Any] = TaskResult(
            task=task,
            id=get_random_string(32),
            status=TaskResultStatus.READY,
            enqueued_at=None,
            started_at=None,
            last_attempted_at=None,
            finished_at=None,
            args=args,
            kwargs=kwargs,
            backend=self.alias,
            errors=[],
            worker_ids=[],
        )
        thread = threading.Thread(target=self._run_in_thread, args=(task_result,), daemon=True)
        transaction.on_commit(thread.start)
        return task_result
