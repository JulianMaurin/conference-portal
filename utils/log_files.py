"""Keep the app running when its log files cannot be written."""

import os
import sys
from pathlib import Path
from typing import Any


#: What a file handler passes on to the console handler that replaces it.
_KEPT_HANDLER_KEYS = ("formatter", "level", "filters")


def log_files_problem(logging_config: dict[str, Any]) -> str:
    """
    Return why a file handler in *logging_config* could not open its file, or "" when all can.

    Creates a missing directory, as Django's logging setup would need. A file that does not exist
    yet only needs a writable directory; one that exists must be writable itself (a root-owned file
    left by an older container, say).
    """
    for handler in logging_config["handlers"].values():
        if "filename" not in handler:
            continue
        path = Path(handler["filename"])
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return f"cannot create {path.parent}: {exc.strerror}"
        if not os.access(path.parent, os.W_OK | os.X_OK):
            return f"{path.parent} is not writable"
        if path.exists() and not os.access(path, os.W_OK):
            return f"{path} is not writable"
    return ""


def fall_back_to_console(logging_config: dict[str, Any]) -> None:
    """
    Replace the file handlers in *logging_config* with console handlers if a file is not writable.

    Without this, Django's logging setup raises on the first file it cannot open, and a container
    that cannot start restarts forever. A deployment whose logs volume had the wrong owner did
    exactly that, tens of thousands of times. The handlers keep their names, formatters, levels and
    filters, so the loggers need no change, and the lines still reach ``docker logs``.
    """
    problem = log_files_problem(logging_config)
    if not problem:
        return
    handlers = logging_config["handlers"]
    for name, handler in handlers.items():
        if "filename" in handler:
            kept = {key: handler[key] for key in _KEPT_HANDLER_KEYS if key in handler}
            handlers[name] = {"class": "logging.StreamHandler", **kept}
    print(  # noqa: T201  # logging is not set up yet, and this must be seen
        f"WARNING: log files disabled, logging to the console instead: {problem}. "
        "Give the app's user (65532 in the image) ownership of the logs directory.",
        file=sys.stderr,
    )
