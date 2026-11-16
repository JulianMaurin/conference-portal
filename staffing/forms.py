"""Forms for the staffing pages."""

from decimal import Decimal
from typing import Any

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import VolunteerProfile


MINUTES_PER_HOUR = 60


class VolunteerProfileForm(forms.ModelForm[VolunteerProfile]):
    """
    The volunteer's limits for one event: how much per day, and a note for the organizers.

    The daily limit is asked in hours, because that is how people think about it, and stored in
    minutes, because that is what duty lengths are measured in.
    """

    max_hours_per_day = forms.DecimalField(
        required=False,
        min_value=Decimal("0.5"),
        max_value=Decimal(24),
        decimal_places=1,
        label=_("Most hours on duty per day"),
        help_text=_("Leave empty for no limit."),
        widget=forms.NumberInput(attrs={"step": "0.5", "class": "form-input w-24"}),
    )

    class Meta:
        """Meta class for VolunteerProfileForm."""

        model = VolunteerProfile
        fields = ("note",)
        labels = {"note": _("Note for the organizers")}  # noqa: RUF012
        help_texts = {"note": ""}  # noqa: RUF012
        widgets = {"note": forms.TextInput(attrs={"class": "form-input w-full"})}  # noqa: RUF012

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Show the stored minutes as hours."""
        super().__init__(*args, **kwargs)
        minutes = self.instance.max_minutes_per_day
        if minutes:
            self.fields["max_hours_per_day"].initial = Decimal(minutes) / MINUTES_PER_HOUR

    def save(self, commit: bool = True) -> VolunteerProfile:  # noqa: FBT001, FBT002
        """Store the daily limit in minutes along with the note."""
        hours = self.cleaned_data.get("max_hours_per_day")
        self.instance.max_minutes_per_day = int(hours * MINUTES_PER_HOUR) if hours else None
        return super().save(commit=commit)
