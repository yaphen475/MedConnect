import re
from datetime import date as date_type, timezone as datetime_timezone

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Max
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime
from django.utils import formats, timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from apps.agenda import services
from apps.agenda.forms import DirectAppointmentForm, SlotRequestForm
from apps.agenda.models import Appointment
from apps.core.permissions import role_required
from apps.core.sse import streaming_response

DOCTOR = "DOCTOR"
SECRETARY = "SECRETARY"
PATIENT = "PATIENT"
CURSOR_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])?"
)


def _appointments_visible_to(user):
    appointments = Appointment.objects.all()
    if user.role == PATIENT:
        appointments = appointments.filter(patient__user=user)
    return appointments


def _appointment_cursor(user):
    latest_update = _appointments_visible_to(user).aggregate(
        latest=Max("updated_at")
    )["latest"]
    return (latest_update or timezone.now()).isoformat()


def _selected_date(request):
    raw = request.GET.get("date")
    try:
        return date_type.fromisoformat(raw)
    except (TypeError, ValueError):
        return timezone.localdate()


def _shift(day, offset):
    ordinal = day.toordinal() + offset
    if 1 <= ordinal <= date_type.max.toordinal():
        return date_type.fromordinal(ordinal)
    return None


# --- Patient side (US-05, US-06, US-09, US-10, US-18) ---------------------


@role_required(PATIENT)
def slot_list(request):
    """US-05 / US-18: automatically detected available slots."""
    day = _selected_date(request)
    slots = services.available_slots(day)
    context = {
        "day": day,
        "slots": slots,
        "previous_day": _shift(day, -1),
        "next_day": _shift(day, 1),
        "closed": day.weekday() not in services.OPEN_WEEKDAYS,
        "section": "slots",
    }
    return render(request, "agenda/slots.html", context)


@role_required(PATIENT)
@require_POST
def slot_request(request):
    """US-06 / RG-02 / RG-03: a patient only asks for a free slot."""
    form = SlotRequestForm(request.POST)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect("agenda:slots")

    try:
        appointment = services.request_appointment(
            date=form.cleaned_data["date"],
            start_time=form.cleaned_data["start_time"],
            requester=request.user,
            motif=form.cleaned_data["motif"].strip(),
        )
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return redirect("agenda:slots")

    messages.success(
        request,
        _(
            "Request sent for %(date)s at %(time)s — waiting for the "
            "secretary."
        )
        % {
            "date": formats.date_format(appointment.date),
            "time": formats.time_format(appointment.start_time),
        },
    )
    return redirect("agenda:my")


@role_required(PATIENT)
def my_appointments(request):
    """US-09 / US-10: the patient only sees his own appointments."""
    cursor = _appointment_cursor(request.user)
    appointments = Appointment.objects.filter(
        patient__user=request.user
    ).select_related("patient")
    context = {
        "appointments": appointments,
        "appointment_cursor": cursor,
        "section": "my-appointments",
    }
    return render(request, "agenda/my.html", context)


# --- Secretary side (US-07, US-08) ----------------------------------------


@role_required(SECRETARY)
def requests_list(request):
    """US-07: pending requests, accept or refuse (RG-1: secretary only)."""
    cursor = _appointment_cursor(request.user)
    pending = (
        Appointment.objects.filter(status=Appointment.Status.PENDING)
        .select_related("patient")
        .defer("motif")
    )
    processed = (
        Appointment.objects.exclude(status=Appointment.Status.PENDING)
        .select_related("patient", "processed_by")
        .defer("motif")[:10]
    )
    context = {
        "pending": pending,
        "processed": processed,
        "appointment_cursor": cursor,
        "section": "requests",
    }
    return render(request, "agenda/requests.html", context)


@role_required(DOCTOR, SECRETARY, PATIENT)
@require_GET
def live_updates(request):
    raw_cursor = request.headers.get("Last-Event-ID") or request.GET.get("since")
    try:
        if not CURSOR_PATTERN.fullmatch(raw_cursor or ""):
            raise ValueError
        cursor = parse_datetime(raw_cursor)
        if cursor is None:
            raise ValueError
        if timezone.is_naive(cursor):
            cursor = timezone.make_aware(cursor)
        cursor = cursor.astimezone(datetime_timezone.utc)
    except (ValueError, OverflowError):
        return HttpResponseBadRequest(_("Invalid appointment cursor."))

    appointments = _appointments_visible_to(request.user)

    def poll_appointments():
        nonlocal cursor
        latest_update = appointments.filter(updated_at__gt=cursor).aggregate(
            latest=Max("updated_at")
        )["latest"]
        if latest_update is None:
            return []
        cursor = latest_update
        return [
            (
                {"updated_at": latest_update.isoformat()},
                "appointments-changed",
                latest_update.isoformat(),
            )
        ]

    return streaming_response(request, poll_appointments)


def _transition_appointment(request, pk, status):
    try:
        return services.transition_appointment(pk, status, actor=request.user)
    except Appointment.DoesNotExist as error:
        raise Http404 from error
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return None


@role_required(SECRETARY)
@require_POST
def confirm_request(request, pk):
    """US-07 / RG-01 / RG-04 / RG-05: only one confirmed appointment per slot."""
    appointment = _transition_appointment(request, pk, Appointment.Status.CONFIRMED)
    if appointment is not None:
        messages.success(
            request,
            _(
                "Appointment confirmed for %(patient)s on %(date)s at "
                "%(time)s."
            )
            % {
                "patient": appointment.patient,
                "date": formats.date_format(appointment.date),
                "time": formats.time_format(appointment.start_time),
            },
        )
    return redirect("agenda:requests")


@role_required(SECRETARY)
@require_POST
def refuse_request(request, pk):
    appointment = _transition_appointment(request, pk, Appointment.Status.REFUSED)
    if appointment is not None:
        messages.info(request, _("Request refused. The slot stays available."))
    return redirect("agenda:requests")


def _save_appointment_form(form, user, pk=None):
    if not form.is_valid():
        if pk is not None:
            get_object_or_404(Appointment.objects.only("pk"), pk=pk)
        return False
    try:
        services.save_appointment(actor=user, pk=pk, **form.cleaned_data)
    except Appointment.DoesNotExist as error:
        raise Http404 from error
    except ValidationError as error:
        form.add_error(None, error)
        return False
    return True


@role_required(SECRETARY)
def agenda_create(request):
    """US-08: the secretary can add an appointment directly (confirmed)."""
    if request.method == "POST":
        form = DirectAppointmentForm(request.POST)
        if _save_appointment_form(form, request.user):
            messages.success(request, _("Appointment added to the agenda."))
            return redirect("agenda:view")
    else:
        form = DirectAppointmentForm(initial={"date": _selected_date(request)})
    return render(
        request,
        "agenda/appointment_form.html",
        {
            "form": form,
            "title": _("New appointment"),
            "section": "agenda",
        },
    )


@role_required(SECRETARY)
def agenda_edit(request, pk):
    if request.method == "POST":
        form = DirectAppointmentForm(request.POST)
        if _save_appointment_form(form, request.user, pk):
            messages.success(request, _("Appointment updated."))
            return redirect("agenda:view")
    else:
        appointment = get_object_or_404(Appointment.objects.defer("motif"), pk=pk)
        form = DirectAppointmentForm(instance=appointment)
    return render(
        request,
        "agenda/appointment_form.html",
        {
            "form": form,
            "title": _("Edit appointment #%(pk)s")
            % {"pk": pk},
            "section": "agenda",
        },
    )


@role_required(SECRETARY)
@require_POST
def agenda_cancel(request, pk):
    appointment = _transition_appointment(request, pk, Appointment.Status.CANCELLED)
    if appointment is not None:
        messages.info(
            request, _("Appointment cancelled, the slot is available again.")
        )
    return redirect("agenda:view")


# --- Doctor side (US-09) ---------------------------------------------------


@role_required(DOCTOR, SECRETARY)
def agenda_view(request):
    """US-08 / US-09: consultation of the cabinet agenda."""
    cursor = _appointment_cursor(request.user)
    day = _selected_date(request)
    appointments = (
        Appointment.objects.filter(date=day)
        .exclude(status=Appointment.Status.REFUSED)
        .select_related("patient", "requested_by")
    )
    show_private_notes = request.user.role == DOCTOR
    if not show_private_notes:
        appointments = appointments.defer("motif")
    context = {
        "appointments": appointments,
        "day": day,
        "previous_day": _shift(day, -1),
        "next_day": _shift(day, 1),
        "available_count": len(services.available_slots(day)),
        "is_secretary": request.user.role == SECRETARY,
        "show_private_notes": show_private_notes,
        "appointment_cursor": cursor,
        "section": "agenda",
    }
    return render(request, "agenda/agenda.html", context)
