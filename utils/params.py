"""Parse numbers out of query strings and form fields without letting bad input raise."""

from typing import Final


# The largest value a PostgreSQL bigint holds, which is what Django's BigAutoField maps to. A larger
# id cannot name a row, and passing one to a query raises DataError instead of finding nothing.
MAX_DB_ID: Final = 2**63 - 1
# Digits in MAX_DB_ID. Longer input is rejected before int() runs, which also keeps int() clear of
# its own limit on very long digit strings (it raises ValueError past 4300 digits).
_MAX_DIGITS: Final = len(str(MAX_DB_ID))


def parse_int(raw: str | None, *, low: int = 0, high: int = MAX_DB_ID) -> int | None:
    """
    Return *raw* as an integer between *low* and *high*, or None when it is not one.

    ``str.isdigit()`` alone is not enough: it is True for "²" and other Unicode digits that int()
    then refuses, so a check-then-convert turned a crafted parameter into a 500. Only ASCII digits
    are accepted, with surrounding whitespace ignored.
    """
    text = (raw or "").strip()
    if not (text.isascii() and text.isdigit()) or len(text) > _MAX_DIGITS:
        return None
    value = int(text)
    return value if low <= value <= high else None


def parse_id(raw: str | None) -> int | None:
    """Return *raw* as a database id (1 up to bigint's maximum), or None when it is not one."""
    return parse_int(raw, low=1)
