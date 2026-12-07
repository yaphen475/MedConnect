from django import forms
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User
from apps.messaging.services import allowed_recipients


class ComposeForm(forms.Form):
    recipient = forms.ModelChoiceField(
        label=_("Recipient"),
        queryset=User.objects.none(),
        error_messages={
            "invalid_choice": _(
                "Select a valid choice. This recipient cannot currently receive messages from you."
            ),
        },
    )
    body = forms.CharField(
        label=_("Message"),
        widget=forms.Textarea(attrs={"rows": 4, "class": "form-control"}),
    )

    def __init__(self, *args, sender=None, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = User.objects.none()
        if sender is not None:
            queryset = allowed_recipients(sender)
        self.fields["recipient"].queryset = queryset
        self.fields["recipient"].widget.attrs.setdefault(
            "class", "form-select"
        )
