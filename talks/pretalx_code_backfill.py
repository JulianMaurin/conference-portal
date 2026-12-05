"""
Fill in ``Talk.pretalx_code`` and merge talks that share a code within one event.

Used by migration 0042, before 0043 adds the unique constraint. Kept out of the migration so tests
can run it against the real models. The functions take the model class as an argument, so the
migration can pass its historical model.
"""

from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction
from django.db.models import Count
from django.db.models.functions import Upper

from talks.models import pretalx_code_from_link


if TYPE_CHECKING:
    from collections.abc import Callable


#: Talks written per UPDATE while backfilling.
_BATCH_SIZE = 500


def backfill_pretalx_codes(talk_model: Any) -> None:
    """Set ``pretalx_code`` on every talk from its ``pretalx_link``, as ``Talk.save`` would."""
    batch = []
    for talk in talk_model.objects.only("pk", "pretalx_link").iterator():
        talk.pretalx_code = pretalx_code_from_link(talk.pretalx_link)
        batch.append(talk)
        if len(batch) >= _BATCH_SIZE:
            talk_model.objects.bulk_update(batch, ["pretalx_code"])
            batch = []
    if batch:
        talk_model.objects.bulk_update(batch, ["pretalx_code"])


def merge_duplicate_talks(talk_model: Any, log: Callable[[str], None]) -> int:
    """
    Merge every group of talks that share a Pretalx code in one event, and return how many went.

    The oldest talk (lowest id) is kept, as the importer did when it met duplicates. Everything
    that points at a newer copy (saved talks, ratings, questions, staffing rows, pending changes)
    is moved to the kept talk first, so no attendee or volunteer data is lost with the copy. A row
    that cannot move because the kept talk already has its twin (a user who saved both copies, say)
    is dropped: the kept talk holds the same fact.
    """
    groups = (
        talk_model.objects.exclude(pretalx_code="")
        .values("event_id", code=Upper("pretalx_code"))
        .annotate(copies=Count("pk"))
        .filter(copies__gt=1)
    )
    removed = 0
    for group in groups:
        talks = list(
            talk_model.objects.filter(
                event_id=group["event_id"], pretalx_code__iexact=group["code"]
            ).order_by("pk"),
        )
        keep, extras = talks[0], talks[1:]
        for extra in extras:
            _move_relations(talk_model, keep, extra)
            extra.delete()
            removed += 1
        log(
            f"Pretalx code {group['code']} in event {group['event_id']}: kept talk {keep.pk}, "
            f"merged {', '.join(str(talk.pk) for talk in extras)} into it.",
        )
    return removed


def _move_relations(talk_model: Any, keep: Any, extra: Any) -> None:
    """
    Point every row that refers to *extra* at *keep* instead.

    ``_meta`` and ``_base_manager`` are Django's documented model API, despite the underscore. The
    base manager also reaches rows a default manager would filter out.
    """
    meta = talk_model._meta  # noqa: SLF001
    for relation in meta.related_objects:
        if relation.many_to_many:
            accessor = relation.get_accessor_name()
            getattr(keep, accessor).add(*getattr(extra, accessor).all())
            continue
        field = relation.field.name
        rows = relation.related_model._base_manager.filter(**{field: extra})  # noqa: SLF001
        for row in rows:
            _repoint(row, field, keep)
    for field in meta.many_to_many:
        getattr(keep, field.name).add(*getattr(extra, field.name).all())


def _repoint(row: Any, field: str, keep: Any) -> None:
    """Move *row* to *keep*, or delete it when *keep* already has a row like it."""
    setattr(row, field, keep)
    try:
        with transaction.atomic():
            row.save(update_fields=[field])
    except IntegrityError:
        row.delete()
