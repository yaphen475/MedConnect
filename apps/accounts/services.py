from contextlib import contextmanager
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, connection, transaction
from django.db.models import F
from django.utils.translation import gettext as _

from apps.accounts.models import User
from apps.patients.models import Patient


@contextmanager
def serialized_account_write():
    try:
        with transaction.atomic():
            if connection.vendor == "sqlite":
                User.objects.filter(pk__isnull=True).update(
                    session_version=F("session_version")
                )
            yield
    except OperationalError as error:
        code = getattr(error.__cause__, "sqlite_errorcode", None)
        if code is None or (code & 0xFF) not in (SQLITE_BUSY, SQLITE_LOCKED):
            raise
        raise ValidationError(_("Accounts are busy. Please try again.")) from error


@contextmanager
def admin_account_write(actor):
    with serialized_account_write():
        active_admins = dict(
            User.objects.select_for_update()
            .filter(role=User.Role.ADMIN, is_active=True)
            .order_by("pk")
            .values_list("pk", "session_version")
        )
        if active_admins.get(actor.pk) != actor.session_version:
            raise PermissionDenied
        yield


def validate_account_access_change(account, *, actor, role, is_active):
    if account.role == User.Role.ADMIN and account.is_active and (
        role != User.Role.ADMIN or not is_active
    ):
        if not (
            User.objects.filter(role=User.Role.ADMIN, is_active=True)
            .exclude(pk=account.pk)
            .exists()
        ):
            raise ValidationError(_("The last active administrator must retain access."))
        if account.pk == actor.pk:
            raise ValidationError(
                _("You cannot deactivate or demote your own administrator account.")
            )

    if role != account.role and any(
        related.exists()
        for related in (
            Patient.objects.filter(user=account),
            account.requested_appointments,
            account.processed_appointments,
            account.authored_reports,
            account.voided_reports,
            account.authored_prescriptions,
            account.conversations,
            account.sent_messages,
        )
    ):
        raise ValidationError(
            _("The role cannot change because this account is linked to protected records.")
        )
