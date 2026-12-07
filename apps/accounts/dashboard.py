from django.db.models import Count, Q
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.navigation import ROLE_LABELS
from apps.agenda.models import Appointment


PREVIEW_LIMIT = 5


def dashboard_overview(user):
    if user.role == User.Role.ADMIN:
        return _account_overview()
    if user.role not in (User.Role.DOCTOR, User.Role.SECRETARY, User.Role.PATIENT):
        return {}

    now = timezone.localtime(timezone=timezone.get_default_timezone())
    appointments = Appointment.objects.all()
    if user.role == User.Role.PATIENT:
        appointments = appointments.filter(patient__user=user)

    confirmed = appointments.filter(status=Appointment.Status.CONFIRMED).order_by(
        "date", "start_time", "pk"
    )
    upcoming = Q(date__gt=now.date()) | Q(date=now.date(), start_time__gt=now.time())

    if user.role == User.Role.PATIENT:
        next_appointment = confirmed.filter(upcoming).only("date", "start_time").first()
        requests = appointments.filter(
            Q(requested_by__isnull=False)
            | Q(status__in=(Appointment.Status.PENDING, Appointment.Status.REFUSED))
        )
        return {
            "next_appointment": next_appointment,
            "pending_count": appointments.filter(status=Appointment.Status.PENDING).count(),
            "recent_requests": requests.only("date", "start_time", "status").order_by(
                "-created_at", "-pk"
            )[:PREVIEW_LIMIT],
        }

    schedule = confirmed.select_related("patient__user").only(
        "date",
        "start_time",
        "patient__first_name",
        "patient__last_name",
        "patient__user__username",
    )
    if user.role == User.Role.SECRETARY:
        return {
            "pending_count": appointments.filter(status=Appointment.Status.PENDING).count(),
            "today_appointments": schedule.filter(date=now.date()),
            "upcoming_appointments": schedule.filter(date__gt=now.date())[:PREVIEW_LIMIT],
        }

    future = schedule.filter(upcoming)
    return {
        "future_count": future.count(),
        "upcoming_appointments": future[:PREVIEW_LIMIT],
    }


def _account_overview():
    accounts = User.objects.values("role").annotate(
        total=Count("pk"), active=Count("pk", filter=Q(is_active=True))
    )
    totals_by_role = {row["role"]: row["total"] for row in accounts}
    active_count = sum(row["active"] for row in accounts)
    return {
        "active_count": active_count,
        "inactive_count": sum(totals_by_role.values()) - active_count,
        "role_counts": [
            (label, totals_by_role.get(role, 0)) for role, label in ROLE_LABELS.items()
        ],
    }
