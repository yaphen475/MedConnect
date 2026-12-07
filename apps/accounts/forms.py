from django import forms
from django.contrib.auth.forms import UserCreationForm, UsernameField
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User
from apps.accounts.services import validate_account_access_change


class AccountFieldsMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs["class"] = (
                "form-select" if name == "role" else "form-control"
            )
        self.fields["username"].label = _("Username")
        self.fields["role"].label = _("Role")


class AccountCreationForm(AccountFieldsMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "role")


class AccountEditForm(AccountFieldsMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("username", "role")
        field_classes = {"username": UsernameField}

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor

    def clean_username(self):
        username = self.cleaned_data["username"]
        if username != self.instance.username and (
            User.objects.filter(username__iexact=username)
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            raise self.instance.unique_error_message(User, ["username"])
        return username

    def clean_role(self):
        role = self.cleaned_data["role"]
        validate_account_access_change(
            self.instance, actor=self.actor, role=role, is_active=self.instance.is_active
        )
        return role
