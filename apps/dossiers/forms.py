from django import forms
from django.forms import inlineformset_factory
from django.utils.translation import gettext_lazy as _

from apps.dossiers.models import MedicalReport, Prescription, PrescriptionItem
from apps.patients.models import Patient


class MedicalReportForm(forms.ModelForm):
    class Meta:
        model = MedicalReport
        fields = ["patient", "consultation_date", "title", "content"]
        widgets = {
            "consultation_date": forms.DateInput(
                attrs={"type": "date"}, format="%Y-%m-%d"
            ),
            "content": forms.Textarea(attrs={"rows": 6}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["patient"].queryset = Patient.objects.select_related("user")
        self.fields["patient"].widget.attrs.setdefault("class", "form-select")
        for name in ("consultation_date", "title", "content"):
            self.fields[name].widget.attrs.setdefault("class", "form-control")
        self.fields["patient"].label = _("Patient")
        self.fields["consultation_date"].label = _("Consultation date")
        self.fields["title"].label = _("Title")
        self.fields["content"].label = _("Content")


class MedicalReportVoidForm(forms.Form):
    reason = forms.CharField(
        label=_("Reason for voiding"),
        max_length=MedicalReport._meta.get_field("void_reason").max_length,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )


class PrescriptionForm(forms.ModelForm):
    class Meta:
        model = Prescription
        fields = ["patient", "issued_date", "title", "notes"]
        widgets = {
            "issued_date": forms.DateInput(
                attrs={"type": "date"}, format="%Y-%m-%d"
            ),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk is None:
            self.initial.setdefault("title", _("Demonstration prescription"))
        self.fields["patient"].queryset = Patient.objects.select_related("user")
        self.fields["patient"].widget.attrs.setdefault("class", "form-select")
        for name in ("issued_date", "title", "notes"):
            self.fields[name].widget.attrs.setdefault("class", "form-control")
        self.fields["patient"].label = _("Patient")
        self.fields["issued_date"].label = _("Issued date")
        self.fields["title"].label = _("Title")
        self.fields["notes"].label = _("Notes")


class PrescriptionItemForm(forms.ModelForm):
    class Meta:
        model = PrescriptionItem
        fields = ["medication", "dosage", "instructions"]
        widgets = {
            "medication": forms.TextInput(attrs={"class": "form-control"}),
            "dosage": forms.TextInput(attrs={"class": "form-control"}),
            "instructions": forms.TextInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["medication"].label = _("Medication")
        self.fields["dosage"].label = _("Dosage")
        self.fields["instructions"].label = _("Instructions")


PrescriptionItemFormSet = inlineformset_factory(
    Prescription,
    PrescriptionItem,
    form=PrescriptionItemForm,
    extra=3,
    can_delete=False,
)
