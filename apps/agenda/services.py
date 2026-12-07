from contextlib import contextmanager
from datetime import date as date_type, datetime, time, timedelta
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.models import User
from apps.agenda.models import Appointment
from apps.patients.models import Patient

OPENING_TIME = time(9, 0)
CLOSING_TIME = time(17, 0)
SLOT_MINUTES = 30
OPEN_WEEKDAYS = (0, 1, 2, 3, 4)


@contextmanager
def _serialized_schedule_write():
    try:
        with transaction.atomic():
            Appointment.objects.filter(pk__isnull=True).update(status=F("status"))
            yield
    except OperationalError as error:
        code = getattr(error.__cause__, "sqlite_errorcode", None)
        if code is None or (code & 0xFF) not in (SQLITE_BUSY, SQLITE_LOCKED):
            raise
        raise ValidationError(
            _("The appointment could not be saved because the schedule changed.")
        ) from error


def _require_current_actor(actor, role):
    if not User.objects.filter(
        pk=actor.pk, role=role, is_active=True, session_version=actor.session_version
    ).exists():
        raise PermissionDenied


def request_appointment(*, date, start_time, requester, motif=""):
    with _serialized_schedule_write():
        _require_current_actor(requester, User.Role.PATIENT)
        if not is_slot_available(date, start_time):
            raise ValidationError(
                _("This slot is no longer available, please pick another one.")
            )
        patient, _created = Patient.objects.get_or_create(
            user=requester,
            defaults={
                "first_name": requester.first_name or "",
                "last_name": requester.last_name or "",
            },
        )
        if Appointment.objects.filter(
            patient=patient,
            date=date,
            start_time=start_time,
            status=Appointment.Status.PENDING,
        ).exists():
            raise ValidationError(
                _("You already have a pending request for this appointment slot.")
            )
        return Appointment.objects.create(
            patient=patient,
            date=date,
            start_time=start_time,
            motif=motif,
            status=Appointment.Status.PENDING,
            requested_by=requester,
        )


def save_appointment(*, patient, date, start_time, actor, pk=None):
    with _serialized_schedule_write():
        _require_current_actor(actor, User.Role.SECRETARY)
        if pk is None:
            appointment = Appointment(
                status=Appointment.Status.CONFIRMED, processed_by=actor
            )
        else:
            appointment = Appointment.objects.defer("motif").get(pk=pk)
            if not appointment.is_editable:
                raise ValidationError(
                    _("Only pending or confirmed appointments can be edited.")
                )
            if (
                appointment.patient_id != patient.pk
                and (
                    appointment.requested_by_id is not None
                    or Appointment.objects.filter(pk=pk).exclude(motif="").exists()
                )
            ):
                raise ValidationError(
                    _("The patient cannot be changed for this appointment.")
                )

        appointment.patient = patient
        appointment.date = date
        appointment.start_time = start_time
        _validate_appointment_slot(appointment)

        if pk is None:
            appointment.save()
        else:
            appointment.save(
                update_fields=["patient", "date", "start_time", "updated_at"]
            )


def transition_appointment(pk, status, *, actor):
    if status == Appointment.Status.CANCELLED:
        required_status = Appointment.Status.CONFIRMED
        error = _("Only a confirmed appointment can be cancelled.")
    elif status in (Appointment.Status.CONFIRMED, Appointment.Status.REFUSED):
        required_status = Appointment.Status.PENDING
        error = _("This request has already been processed.")
    else:
        raise ValueError(f"Unsupported appointment transition: {status}")

    with _serialized_schedule_write():
        _require_current_actor(actor, User.Role.SECRETARY)
        appointment = (
            Appointment.objects.select_related("patient").defer("motif").get(pk=pk)
        )
        if appointment.status != required_status:
            raise ValidationError(error)
        if status == Appointment.Status.CONFIRMED:
            _validate_appointment_slot(appointment)
        appointment.status = status
        appointment.processed_by = actor
        appointment.save(update_fields=["status", "processed_by", "updated_at"])
        return appointment


def _validate_appointment_slot(appointment):
    error = slot_validation_error(
        appointment.date,
        appointment.start_time,
        appointment.duration_minutes,
        exclude_pk=appointment.pk,
    )
    if error:
        raise ValidationError(error)


def practice_slots(day: date_type):
    if day.weekday() not in OPEN_WEEKDAYS:
        return []
    slots = []
    current = datetime.combine(day, OPENING_TIME)
    end = datetime.combine(day, CLOSING_TIME)
    while current < end:
        slots.append(current.time())
        current += timedelta(minutes=SLOT_MINUTES)
    return slots


def occupied_times(day: date_type):
    appointments = list(_confirmed_appointments(day))
    return {
        slot
        for slot in practice_slots(day)
        if _overlaps(appointments, day, slot, SLOT_MINUTES)
    }


def available_slots(day: date_type):
    appointments = list(_confirmed_appointments(day))
    return [
        slot
        for slot in practice_slots(day)
        if _slot_error(
            day,
            slot,
            SLOT_MINUTES,
            appointments=appointments,
        )
        is None
    ]


def is_slot_available(
    day: date_type,
    start_time: time,
    duration_minutes=SLOT_MINUTES,
    exclude_pk=None,
):
    return (
        slot_validation_error(
            day,
            start_time,
            duration_minutes,
            exclude_pk=exclude_pk,
        )
        is None
    )


def slot_validation_error(
    day,
    start_time,
    duration_minutes,
    exclude_pk=None,
):
    appointments = list(_confirmed_appointments(day, exclude_pk=exclude_pk))
    return _slot_error(
        day,
        start_time,
        duration_minutes,
        appointments=appointments,
    )


def _confirmed_appointments(day, exclude_pk=None):
    queryset = Appointment.objects.filter(
        date=day,
        status=Appointment.Status.CONFIRMED,
    )
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset.only("date", "start_time", "duration_minutes")


def _slot_error(
    day,
    start_time,
    duration_minutes,
    appointments,
):
    if duration_minutes is None or duration_minutes <= 0:
        return _("Appointment duration must be greater than zero.")
    if day.weekday() not in OPEN_WEEKDAYS:
        return _("This time is outside the practice opening hours.")

    candidate_start = datetime.combine(day, start_time)
    opening = datetime.combine(day, OPENING_TIME)
    closing = datetime.combine(day, CLOSING_TIME)
    remaining_minutes = (closing - candidate_start).total_seconds() / 60
    slot_seconds = SLOT_MINUTES * 60

    if candidate_start < opening or duration_minutes > remaining_minutes:
        return _("This time is outside the practice opening hours.")
    if (candidate_start - opening).total_seconds() % slot_seconds:
        return _("This time is outside the practice opening hours.")
    if _is_past(day, start_time):
        return _("Appointments cannot be scheduled in the past.")
    if _overlaps(appointments, day, start_time, duration_minutes):
        return _(
            "This slot already hosts a confirmed appointment or overlaps "
            "an already confirmed appointment."
        )
    return None


def _overlaps(appointments, day, start_time, duration_minutes):
    candidate_start = datetime.combine(day, start_time)
    candidate_duration = timedelta(minutes=duration_minutes)
    for appointment in appointments:
        existing_start = datetime.combine(
            appointment.date,
            appointment.start_time,
        )
        existing_duration = timedelta(minutes=appointment.duration_minutes)
        if (
            candidate_start - existing_start < existing_duration
            and existing_start - candidate_start < candidate_duration
        ):
            return True
    return False


def _is_past(day, start_time):
    now = timezone.localtime()
    if day != now.date():
        return day < now.date()
    return start_time <= now.time()
