from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", _("Administrateur technique")
        DOCTOR = "DOCTOR", _("Médecin")
        SECRETARY = "SECRETARY", _("Secrétaire médicale")
        PATIENT = "PATIENT", _("Patient")

    role = models.CharField(max_length=20, choices=Role.choices)
    session_version = models.PositiveIntegerField(default=0, editable=False)

    REQUIRED_FIELDS = ["role"]

    def _get_session_auth_hash(self, secret=None):
        if self.session_version == 0:
            return super()._get_session_auth_hash(secret=secret)
        return salted_hmac(
            "apps.accounts.User.session_auth_hash",
            f"{self.password}:{self.session_version}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    role__in=("ADMIN", "DOCTOR", "SECRETARY", "PATIENT")
                ),
                name="accounts_user_valid_role",
            )
        ]
