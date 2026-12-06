from django import forms
from django.utils.translation import gettext_lazy as _

from apps.agenda.models import Appointment
from apps.patients.models import Patient


class DirectAppointmentForm(forms.ModelForm):
    class Meta:
        model = Appointment
        fields = ["patient", "date", "start_time", "motif"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "start_time": forms.TimeInput(
                attrs={"type": "time"}, format="%H:%M"
            ),
            "motif": forms.TextInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["patient"].queryset = Patient.objects.all()
        self.fields["patient"].widget.attrs.setdefault("class", "form-select")
        self.fields["date"].widget.attrs.setdefault("class", "form-control")
        self.fields["start_time"].widget.attrs.setdefault(
            "class", "form-control"
        )
        self.fields["patient"].label = _("Patient")
        self.fields["date"].label = _("Date")
        self.fields["start_time"].label = _("Start time")
        self.fields["motif"].label = _("Reason for the visit")
