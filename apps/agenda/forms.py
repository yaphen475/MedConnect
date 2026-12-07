from django import forms
from django.utils.translation import gettext_lazy as _

from apps.agenda.models import Appointment
from apps.patients.models import Patient


class SlotRequestForm(forms.Form):
    date = forms.DateField(input_formats=["%Y-%m-%d"])
    start_time = forms.TimeField(
        input_formats=["%H:%M"],
        error_messages={
            "required": _("Please choose one of the proposed slots."),
            "invalid": _("Please choose one of the proposed slots."),
        },
    )
    motif = forms.CharField(
        required=False,
        max_length=Appointment._meta.get_field("motif").max_length,
        strip=False,
    )


class DirectAppointmentForm(forms.ModelForm):
    class Meta:
        model = Appointment
        fields = ["patient", "date", "start_time"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "start_time": forms.TimeInput(
                attrs={"type": "time"}, format="%H:%M"
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["patient"].queryset = Patient.objects.select_related("user")
        self.fields["patient"].widget.attrs.setdefault("class", "form-select")
        self.fields["date"].widget.attrs.setdefault("class", "form-control")
        self.fields["start_time"].widget.attrs.setdefault(
            "class", "form-control"
        )
        self.fields["patient"].label = _("Patient")
        self.fields["date"].label = _("Date")
        self.fields["start_time"].label = _("Start time")
