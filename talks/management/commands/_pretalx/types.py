"""Shared enums and protocols for the Pretalx importer."""

from enum import Enum
from typing import Protocol


#: Stand-in the client records for an unparsable submission whose code could not be read. The
#: vanished-talk check looks for it, so both sides must use this one constant.
UNKNOWN_CODE = "?"


class VerbosityLevel(Enum):
    """Django management-command verbosity levels (mirrors the built-in ``--verbosity`` flag)."""

    MINIMAL = 0
    NORMAL = 1
    DETAILED = 2
    DEBUG = 3
    TRACE = 4


class LogFn(Protocol):
    """
    Callback signature accepted by :meth:`ImportContext.log`.

    Matches :meth:`LoggingMixin._log`.
    """

    def __call__(
        self,
        message: str,
        verbosity: VerbosityLevel,
        min_level: VerbosityLevel,
        style: str | None = None,
    ) -> None: ...
