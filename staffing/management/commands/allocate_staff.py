"""Management command that runs the automatic staff allocation for one event."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from events.models import Event
from staffing import allocation
from staffing.models import AllocationRun


EFFORTS = {"quick": 10, "normal": 30, "thorough": 90}


class Command(BaseCommand):
    """
    Compute the staffing plan of an event, and apply it when asked to.

    Does the same as the allocation page. Without ``--apply`` the plan is stored as a preview, which
    an administrator can still look at and apply on that page.
    """

    help = "Plan the staffing of an event from what its volunteers declared"

    def add_arguments(self, parser: CommandParser) -> None:
        """Add the command line arguments."""
        parser.add_argument("--event", required=True, help="Slug of the event to plan")
        parser.add_argument(
            "--mode",
            choices=AllocationRun.Mode.values,
            default=AllocationRun.Mode.FULL,
            help="full replaces unlocked automatic assignments, fill_gaps keeps everything",
        )
        parser.add_argument(
            "--effort",
            choices=sorted(EFFORTS),
            default="normal",
            help="How long to search for a better plan",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Assign the plan at once instead of storing it as a preview",
        )

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        """Run the allocation and print what it did."""
        event = Event.objects.filter(slug=options["event"]).first()
        if event is None:
            msg = f"No event with the slug {options['event']!r}."
            raise CommandError(msg)

        # Through the same check as the allocation page, so a run from the command line never
        # computes alongside one started there.
        try:
            run = allocation.create_run(event, None, options["mode"], EFFORTS[options["effort"]])
        except allocation.RunInProgressError as error:
            msg = f"Run {error.run.pk} for this event is still being computed. Try again later."
            raise CommandError(msg) from error
        allocation.execute_run(run.pk)
        run.refresh_from_db()
        if run.status == AllocationRun.Status.FAILED:
            raise CommandError(run.report.get("error", "The run failed."))

        report, proposal = run.report, run.proposal
        self.stdout.write(
            f"Run {run.pk} for {event.name}: {run.solver_status} in {run.seconds:.1f} s.\n"
            f"Fills {report['filled']} of {report['open_slots']} open spots "
            f"with {report['volunteers']} volunteers.\n"
            f"Adds {len(proposal['add'])}, removes {len(proposal['remove'])}, "
            f"keeps {len(proposal['keep'])}. "
            f"{len(report['unfilled'])} roles stay short, "
            f"{len(report['lost'])} requests are not granted.",
        )
        if options["apply"]:
            allocation.apply_run(run, None)
            self.stdout.write(self.style.SUCCESS("The plan is applied."))
        else:
            self.stdout.write("Stored as a preview. Nothing is assigned yet.")
