from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import date, time, timedelta
from threading import Event, current_thread
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.db import (
    IntegrityError,
    OperationalError,
    close_old_connections,
    connection,
    connections,
    transaction,
)
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from apps.agenda.models import Appointment
from apps.agenda import services
from apps.patients.models import Patient

User = get_user_model()

def future_weekday(weekday):
    today = timezone.localdate()
    days_ahead = (weekday - today.weekday()) % 7
    return today + timedelta(days=days_ahead or 7)


MONDAY = future_weekday(0)
SATURDAY = future_weekday(5)


def open_day_from(day, direction):
    candidate = day + timedelta(days=direction)
    while candidate.weekday() not in services.OPEN_WEEKDAYS:
        candidate += timedelta(days=direction)
    return candidate


class AgendaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user(
            username="doc", password="Pass!2026doc", role=User.Role.DOCTOR
        )
        cls.secretary = User.objects.create_user(
            username="sec", password="Pass!2026sec", role=User.Role.SECRETARY
        )
        cls.patient_a = User.objects.create_user(
            username="pat_a", password="Pass!2026a", role=User.Role.PATIENT
        )
        cls.patient_b = User.objects.create_user(
            username="pat_b", password="Pass!2026b", role=User.Role.PATIENT
        )
        cls.admin = User.objects.create_user(
            username="adm", password="Pass!2026adm", role=User.Role.ADMIN
        )
        cls.file_a = Patient.objects.create(
            user=cls.patient_a, first_name="Alice", last_name="Armand"
        )
        cls.file_b = Patient.objects.create(
            user=cls.patient_b, first_name="Bruno", last_name="Bernard"
        )

    # --- US-05 / US-18: automatic detection of free slots ------------------

    def test_opening_hours_are_generated(self):
        slots = services.practice_slots(MONDAY)
        self.assertEqual(slots[0].hour, 9)
        self.assertEqual(slots[-1].hour, 16)
        self.assertEqual(slots[-1].minute, 30)
        self.assertEqual(services.practice_slots(SATURDAY), [])

    def test_confirmed_appointments_are_removed_from_free_slots(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="09:00",
            status=Appointment.Status.CONFIRMED,
        )
        self.client.force_login(self.patient_a)
        response = self.client.get(
            reverse("agenda:slots"), {"date": MONDAY.isoformat()}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'value="09:00"')
        self.assertContains(response, 'value="09:30"')

    def test_duration_blocks_every_overlapping_slot(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="09:00",
            duration_minutes=60,
            status=Appointment.Status.CONFIRMED,
        )

        self.assertFalse(
            services.is_slot_available(MONDAY, time(9, 30))
        )
        self.assertNotIn(time(9, 30), services.available_slots(MONDAY))
        self.assertTrue(services.is_slot_available(MONDAY, time(10, 0)))

    def test_pending_request_does_not_lock_a_slot(self):
        """RG-05: several requests can target the same slot."""
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="10:00",
            status=Appointment.Status.PENDING,
        )
        self.assertTrue(
            services.is_slot_available(MONDAY, time(9, 0))
        )
        self.assertTrue(services.is_slot_available(MONDAY, time(10, 0)))

    def test_closed_day_is_shown_as_closed(self):
        self.client.force_login(self.patient_a)
        response = self.client.get(
            reverse("agenda:slots"), {"date": SATURDAY.isoformat()}
        )
        self.assertContains(response, "Practice closed")

    # --- US-06 / RG-02 / RG-03: request of a slot -------------------------

    def test_patient_request_creates_pending_appointment(self):
        self.client.force_login(self.patient_a)
        response = self.client.post(
            reverse("agenda:slot_request"),
            {"date": MONDAY.isoformat(), "start_time": "11:00", "motif": "check"},
        )
        self.assertRedirects(response, reverse("agenda:my"))
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertEqual(appointment.patient, self.file_a)
        self.assertEqual(appointment.requested_by, self.patient_a)
        self.assertEqual(appointment.motif, "check")
        # The slot stays available (US-06: not a definitive booking).
        self.assertTrue(services.is_slot_available(MONDAY, appointment.start_time))

    def test_repeated_patient_request_keeps_the_original_pending_request(self):
        self.client.force_login(self.patient_a)
        url = reverse("agenda:slot_request")
        slot = {"date": MONDAY.isoformat(), "start_time": "11:00"}
        first = self.client.post(url, {**slot, "motif": "Original private note"})
        self.assertRedirects(first, reverse("agenda:my"))
        original = Appointment.objects.get()

        for language, message in (
            ("en", "You already have a pending request for this appointment slot."),
            ("fr", "Vous avez déjà une demande de rendez-vous en attente pour ce créneau."),
        ):
            with self.subTest(language=language):
                response = self.client.post(
                    url,
                    {**slot, "motif": "Second private note"},
                    follow=True,
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertRedirects(response, reverse("agenda:slots"))
                self.assertContains(response, message)

        appointment = Appointment.objects.get()
        self.assertEqual(appointment.pk, original.pk)
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertEqual(appointment.motif, original.motif)
        self.assertEqual(appointment.updated_at, original.updated_at)
        self.assertTrue(services.is_slot_available(MONDAY, time(11)))

    def test_refused_and_cancelled_requests_do_not_prevent_a_new_request(self):
        for status in (Appointment.Status.REFUSED, Appointment.Status.CANCELLED):
            Appointment.objects.create(
                patient=self.file_a,
                requested_by=self.patient_a,
                date=MONDAY,
                start_time=time(11),
                status=status,
            )
        self.client.force_login(self.patient_a)

        response = self.client.post(
            reverse("agenda:slot_request"),
            {"date": MONDAY.isoformat(), "start_time": "11:00"},
        )

        self.assertRedirects(response, reverse("agenda:my"))
        self.assertCountEqual(
            Appointment.objects.values_list("status", flat=True),
            [Appointment.Status.REFUSED, Appointment.Status.CANCELLED, Appointment.Status.PENDING],
        )

    def test_multiple_pending_requests_can_share_a_slot(self):
        for user in (self.patient_a, self.patient_b):
            self.client.force_login(user)
            self.client.post(
                reverse("agenda:slot_request"),
                {
                    "date": MONDAY.isoformat(),
                    "start_time": "12:00",
                },
            )

        self.assertEqual(
            Appointment.objects.filter(
                date=MONDAY,
                start_time="12:00",
                status=Appointment.Status.PENDING,
            ).count(),
            2,
        )

    def test_patient_cannot_request_a_past_slot(self):
        past_day = open_day_from(timezone.localdate(), -1)
        self.client.force_login(self.patient_a)

        response = self.client.post(
            reverse("agenda:slot_request"),
            {
                "date": past_day.isoformat(),
                "start_time": "11:00",
            },
            follow=True,
        )

        self.assertContains(response, "no longer available")
        self.assertFalse(Appointment.objects.filter(date=past_day).exists())

    def test_request_on_unavailable_slot_is_refused(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="09:00",
            status=Appointment.Status.CONFIRMED,
        )
        self.client.force_login(self.patient_b)
        response = self.client.post(
            reverse("agenda:slot_request"),
            {"date": MONDAY.isoformat(), "start_time": "09:00"},
            follow=True,
        )
        self.assertContains(response, "no longer available")
        self.assertEqual(
            Appointment.objects.filter(
                start_time="09:00", status=Appointment.Status.PENDING
            ).count(),
            0,
        )

    def test_request_rolls_back_appointment_and_new_profile_on_database_failure(self):
        patient_user = User.objects.create_user(
            username="new_requester", role=User.Role.PATIENT
        )
        self.client.force_login(patient_user)
        save = Appointment.save

        def save_then_fail(appointment, *args, **kwargs):
            save(appointment, *args, **kwargs)
            raise OperationalError("Unexpected appointment write failure")

        with patch.object(Appointment, "save", save_then_fail):
            with self.assertRaisesMessage(
                OperationalError, "Unexpected appointment write failure"
            ):
                self.client.post(
                    reverse("agenda:slot_request"),
                    {"date": MONDAY.isoformat(), "start_time": "11:00"},
                )

        self.assertFalse(Appointment.objects.filter(requested_by=patient_user).exists())
        self.assertFalse(Patient.objects.filter(user=patient_user).exists())

    def test_secretary_cannot_request_a_slot(self):
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("agenda:slot_request"),
            {"date": MONDAY.isoformat(), "start_time": "11:00"},
        )
        self.assertEqual(response.status_code, 403)

    def test_calendar_navigation_handles_invalid_queries_and_date_boundaries(self):
        for user, route in (
            (self.patient_a, "agenda:slots"),
            (self.secretary, "agenda:view"),
        ):
            self.client.force_login(user)
            for value, expected in (
                (None, timezone.localdate()),
                ("2026-02-30", timezone.localdate()),
                ("10000-01-01", timezone.localdate()),
                (date.min.isoformat(), date.min),
                (date.max.isoformat(), date.max),
            ):
                with self.subTest(route=route, value=value):
                    query = {} if value is None else {"date": value}
                    response = self.client.get(reverse(route), query)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["day"], expected)
                    if expected in (date.min, date.max):
                        missing = "previous_day" if expected == date.min else "next_day"
                        adjacent = expected + timedelta(days=1 if expected == date.min else -1)
                        self.assertIsNone(response.context[missing])
                        self.assertContains(response, f'href="?date={adjacent.isoformat()}"')

    def test_patient_request_requires_valid_post_date_without_creating_records(self):
        requester = User.objects.create_user(username="invalid_date", role=User.Role.PATIENT)
        self.client.force_login(requester)
        url = reverse("agenda:slot_request")
        for value, message in (
            (None, "This field is required."),
            ("2026-02-30", "Enter a valid date."),
            ("10000-01-01", "Enter a valid date."),
            ("invalid", "Enter a valid date."),
        ):
            with self.subTest(value=value):
                data = {"start_time": "11:00"}
                if value is not None:
                    data["date"] = value
                response = self.client.post(
                    f"{url}?date={MONDAY.isoformat()}", data, follow=True
                )
                self.assertContains(response, message)
                self.assertFalse(Appointment.objects.exists())
                self.assertFalse(Patient.objects.filter(user=requester).exists())

    def test_patient_note_length_is_validated_before_creating_records(self):
        requester = User.objects.create_user(username="note_limit", role=User.Role.PATIENT)
        self.client.force_login(requester)
        url = reverse("agenda:slot_request")
        data = {"date": MONDAY.isoformat(), "start_time": "11:00"}
        response = self.client.post(
            url, {**data, "motif": "x" * 256}, follow=True, HTTP_ACCEPT_LANGUAGE="fr"
        )
        self.assertContains(response, "255")
        self.assertContains(response, "caractères")
        self.assertFalse(Appointment.objects.exists())
        self.assertFalse(Patient.objects.filter(user=requester).exists())

        response = self.client.post(url, {**data, "motif": "x" * 255})
        self.assertRedirects(response, reverse("agenda:my"))
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.motif, "x" * 255)
        self.assertEqual(appointment.patient.user_id, requester.pk)

    def test_agenda_sse_rejects_invalid_and_out_of_range_cursors(self):
        self.client.force_login(self.secretary)
        url = reverse("agenda:live_updates")
        for value in (
            None,
            "invalid",
            "2026-02-30T12:00:00Z",
            "2026-01-01",
            "0001-01-01T00:00:00+01:00",
            "9999-12-31T23:59:59-01:00",
            "2026-01-01T00:00:00+00:60",
        ):
            with self.subTest(value=value):
                args = {} if value is None else {"since": value}
                response = self.client.get(url, args)
                self.assertContains(response, "Invalid appointment cursor.", status_code=400)
                self.assertFalse(response.streaming)
        response = self.client.get(
            url,
            {"since": timezone.now().isoformat()},
            HTTP_LAST_EVENT_ID="10000-01-01T00:00:00Z",
            HTTP_ACCEPT_LANGUAGE="fr",
        )
        self.assertContains(
            response, "Le repère de mise à jour des rendez-vous est invalide.", status_code=400
        )

    def test_secretary_validation_errors_never_expose_private_notes(self):
        appointment = self._pending(motif="Existing private note")
        self.client.force_login(self.secretary)
        url = reverse("agenda:edit", args=[appointment.pk])
        for value, start in (
            (None, "11:00"),
            ("2026-02-30", "11:00"),
            ("10000-01-01", "11:00"),
            (date.max.isoformat(), "23:59"),
        ):
            with self.subTest(value=value):
                data = {"patient": self.file_a.pk, "start_time": start, "motif": "Forged note"}
                if value is not None:
                    data["date"] = value
                response = self.client.post(url, data, HTTP_ACCEPT_LANGUAGE="fr")
                errors = response.context["form"].errors
                self.assertIn("__all__" if value == date.max.isoformat() else "date", errors)
                self.assertNotContains(response, appointment.motif)
                self.assertNotContains(response, "Forged note")
                appointment.refresh_from_db()
                self.assertEqual(appointment.date, MONDAY)
                self.assertEqual(appointment.motif, "Existing private note")

    # --- US-07 / RG-01: only the secretary processes requests -------------

    def _pending(self, slot="10:30", patient=None, *, motif=""):
        return Appointment.objects.create(
            patient=patient or self.file_a,
            date=MONDAY,
            start_time=slot,
            status=Appointment.Status.PENDING,
            motif=motif,
        )

    def test_staff_writes_reject_authorization_revoked_at_the_write_boundary(self):
        pending = self._pending(motif="Private pending note")
        confirmed = Appointment.objects.create(
            patient=self.file_b,
            date=MONDAY,
            start_time=time(12),
            status=Appointment.Status.CONFIRMED,
            motif="Private confirmed note",
        )
        original_appointments = list(Appointment.objects.order_by("pk").values())
        form_data = {"patient": self.file_a.pk, "date": MONDAY.isoformat(), "start_time": "11:00"}
        operations = (
            ("create", [], form_data),
            ("edit", [pending.pk], form_data),
            ("confirm", [pending.pk], {}),
            ("refuse", [pending.pk], {}),
            ("cancel", [confirmed.pk], {}),
        )
        secretary = User.objects.filter(pk=self.secretary.pk)
        serialized_write = services._serialized_schedule_write
        for change in (
            {"is_active": False},
            {"role": User.Role.PATIENT},
            {"session_version": self.secretary.session_version + 1},
        ):
            for operation, args, data in operations:
                with self.subTest(operation=operation, change=change):
                    secretary.update(
                        is_active=True,
                        role=User.Role.SECRETARY,
                        session_version=self.secretary.session_version,
                    )
                    self.client.force_login(self.secretary)

                    @contextmanager
                    def revoke_before_lock():
                        secretary.update(**change)
                        with serialized_write():
                            yield

                    with patch.object(services, "_serialized_schedule_write", revoke_before_lock):
                        response = self.client.post(reverse(f"agenda:{operation}", args=args), data)

                    self.assertNotContains(response, pending.motif, status_code=403)
                    self.assertNotContains(response, confirmed.motif, status_code=403)
                    self.assertEqual(
                        list(Appointment.objects.order_by("pk").values()), original_appointments
                    )

    def test_secretary_confirms_a_request(self):
        appointment = self._pending(motif="Private appointment note")
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("agenda:confirm", args=[appointment.pk])
        )
        self.assertEqual(response.status_code, 302)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.CONFIRMED)
        self.assertEqual(appointment.processed_by, self.secretary)
        self.assertEqual(appointment.motif, "Private appointment note")
        # RG-04: the confirmed slot is no longer available.
        self.assertFalse(
            services.is_slot_available(appointment.date, appointment.start_time)
        )

    def test_live_updates_streams_appointment_changes_to_secretary(self):
        appointment = self._pending(motif="Private live appointment note")
        since = (appointment.updated_at - timedelta(seconds=1)).isoformat()
        self.client.force_login(self.secretary)

        response = self.client.get(
            reverse("agenda:live_updates"),
            {"since": since},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/event-stream")

        stream = iter(response.streaming_content)
        try:
            self.assertEqual(next(stream), b": connected\n\n")
            appointment.status = Appointment.Status.CONFIRMED
            appointment.save(update_fields=["status", "updated_at"])
            event = next(stream)
            self.assertIn(b"event: appointments-changed", event)
            self.assertNotIn(appointment.motif.encode(), event)
            appointment.refresh_from_db()
            self.assertIn(appointment.updated_at.isoformat().encode(), event)
        finally:
            response.close()

    def test_administrator_cannot_subscribe_to_appointment_updates(self):
        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("agenda:live_updates"),
            {"since": timezone.now().isoformat()},
        )
        self.assertEqual(response.status_code, 403)

    def test_agenda_stream_closes_when_a_secretary_becomes_a_patient(self):
        appointment = self._pending()
        self.client.force_login(self.secretary)
        url = reverse("agenda:live_updates")
        since = appointment.updated_at.isoformat()
        response = self.client.get(url, {"since": since})
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        stream = iter(response.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")

        User.objects.filter(pk=self.secretary.pk).update(role=User.Role.PATIENT)
        Appointment.objects.filter(pk=appointment.pk).update(
            updated_at=appointment.updated_at + timedelta(seconds=1)
        )
        with self.assertRaises(StopIteration):
            next(stream)

        reconnected = self.client.get(url, HTTP_LAST_EVENT_ID=since)
        self.addCleanup(reconnected.close)
        self.assertEqual(reconnected.status_code, 200)
        patient_stream = iter(reconnected.streaming_content)
        self.assertEqual(next(patient_stream), b": connected\n\n")
        with patch("apps.core.sse.HEARTBEAT_INTERVAL_SECONDS", 0):
            self.assertEqual(next(patient_stream), b": keep-alive\n\n")

    def test_patient_live_updates_remain_scoped_to_own_appointments(self):
        own = self._pending(patient=self.file_a)
        other = self._pending(patient=self.file_b)
        since = timezone.now()
        self.client.force_login(self.patient_a)
        response = self.client.get(
            reverse("agenda:live_updates"), {"since": since.isoformat()}
        )
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        stream = iter(response.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")

        Appointment.objects.filter(pk=other.pk).update(
            updated_at=since + timedelta(seconds=2)
        )
        with patch("apps.core.sse.HEARTBEAT_INTERVAL_SECONDS", 0):
            self.assertEqual(next(stream), b": keep-alive\n\n")

        own_update = since + timedelta(seconds=1)
        Appointment.objects.filter(pk=own.pk).update(updated_at=own_update)
        with patch("apps.core.sse.POLL_INTERVAL_SECONDS", 0):
            event = next(stream)
        self.assertIn(b"event: appointments-changed", event)
        self.assertIn(own_update.isoformat().encode(), event)

    def test_simultaneous_agenda_streams_keep_updates_scoped_and_release_resources(self):
        appointment = self._pending(motif="Private live note")
        since = appointment.updated_at
        streams = []
        url = reverse("agenda:live_updates")
        with patch("apps.core.sse.HEARTBEAT_INTERVAL_SECONDS", 0), patch(
            "apps.core.sse.POLL_INTERVAL_SECONDS", 0
        ):
            for viewer in (self.doctor, self.patient_a, self.patient_b):
                client = Client()
                client.force_login(viewer)
                response = client.get(url, {"since": since.isoformat()})
                self.addCleanup(response.close)
                stream = iter(response.streaming_content)
                with self.assertNumQueries(2):
                    self.assertEqual(next(stream), b": connected\n\n")
                with self.assertNumQueries(3):
                    self.assertEqual(next(stream), b": keep-alive\n\n")
                streams.append((response, stream))

            updated = since + timedelta(seconds=1)
            Appointment.objects.filter(pk=appointment.pk).update(updated_at=updated)
            for _, stream in streams[:2]:
                with self.assertNumQueries(5):
                    event = next(stream)
                self.assertIn(f"id: {updated.isoformat()}\n".encode(), event)
                self.assertNotIn(appointment.motif.encode(), event)
            self.assertEqual(next(streams[2][1]), b": keep-alive\n\n")

        with patch("apps.core.sse.close_old_connections", wraps=close_old_connections) as cleanup:
            for response, stream in streams:
                response.close()
                self.assertIsNone(next(stream, None))
            self.assertEqual(cleanup.call_count, len(streams))

    def test_patient_agenda_stream_reconnect_uses_last_event_id_without_replay(self):
        appointment = self._pending()
        since = appointment.updated_at
        last_delivered = since + timedelta(seconds=1)
        after_disconnect = since + timedelta(seconds=2)
        Appointment.objects.filter(pk=appointment.pk).update(updated_at=last_delivered)
        self.client.force_login(self.patient_a)
        url = reverse("agenda:live_updates")
        query = {"since": since.isoformat()}
        first = self.client.get(url, query)
        self.addCleanup(first.close)
        stream = iter(first.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")
        self.assertIn(f"id: {last_delivered.isoformat()}\n".encode(), next(stream))
        first.close()

        Appointment.objects.filter(pk=appointment.pk).update(updated_at=after_disconnect)
        response = self.client.get(url, query, HTTP_LAST_EVENT_ID=last_delivered.isoformat())
        self.addCleanup(response.close)
        resumed = iter(response.streaming_content)
        self.assertEqual(next(resumed), b": connected\n\n")
        self.assertIn(f"id: {after_disconnect.isoformat()}\n".encode(), next(resumed))
        with patch("apps.core.sse.HEARTBEAT_INTERVAL_SECONDS", 0), patch(
            "apps.core.sse.POLL_INTERVAL_SECONDS", 0
        ):
            self.assertEqual(next(resumed), b": keep-alive\n\n")

    def test_doctor_cannot_confirm_a_request(self):
        appointment = self._pending()
        self.client.force_login(self.doctor)
        response = self.client.post(
            reverse("agenda:confirm", args=[appointment.pk])
        )
        self.assertEqual(response.status_code, 403)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.PENDING)

    def test_admin_cannot_confirm_a_request(self):
        appointment = self._pending()
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("agenda:confirm", args=[appointment.pk])
        )
        self.assertEqual(response.status_code, 403)

    def test_a_slot_can_only_host_one_confirmed_appointment(self):
        """RG-05: second confirmation of the same slot is refused."""
        first = self._pending("11:00", patient=self.file_a)
        second = self._pending("11:00", patient=self.file_b)
        self.client.force_login(self.secretary)

        self.client.post(reverse("agenda:confirm", args=[first.pk]))
        response = self.client.post(
            reverse("agenda:confirm", args=[second.pk]), follow=True
        )

        self.assertContains(response, "already confirmed")
        self.assertEqual(
            Appointment.objects.filter(
                date=MONDAY,
                start_time="11:00",
                status=Appointment.Status.CONFIRMED,
            ).count(),
            1,
        )
        second.refresh_from_db()
        self.assertEqual(second.status, Appointment.Status.PENDING)

    def test_overlapping_pending_request_cannot_be_confirmed(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="09:00",
            duration_minutes=60,
            status=Appointment.Status.CONFIRMED,
        )
        pending = self._pending("09:30", patient=self.file_b)
        self.client.force_login(self.secretary)

        response = self.client.post(
            reverse("agenda:confirm", args=[pending.pk]),
            follow=True,
        )

        self.assertContains(response, "overlaps an already confirmed appointment")
        pending.refresh_from_db()
        self.assertEqual(pending.status, Appointment.Status.PENDING)

    def test_refused_request_frees_the_slot(self):
        appointment = self._pending("13:00", motif="Private appointment note")
        self.client.force_login(self.secretary)
        self.client.post(reverse("agenda:refuse", args=[appointment.pk]))
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.REFUSED)
        self.assertEqual(appointment.motif, "Private appointment note")
        self.assertTrue(services.is_slot_available(MONDAY, appointment.start_time))

    def test_cancelling_a_confirmed_appointment_frees_the_slot(self):
        appointment = Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="14:00",
            status=Appointment.Status.CONFIRMED,
            motif="Private appointment note",
        )
        self.client.force_login(self.secretary)
        self.client.post(reverse("agenda:cancel", args=[appointment.pk]))
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.CANCELLED)
        self.assertEqual(appointment.motif, "Private appointment note")
        self.assertTrue(services.is_slot_available(MONDAY, appointment.start_time))

    # --- US-08: secretary manages the agenda ------------------------------

    def test_secretary_adds_an_appointment_directly(self):
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_a.pk,
                "date": MONDAY.isoformat(),
                "start_time": "15:00",
                "motif": "direct",
            },
        )
        self.assertEqual(response.status_code, 302)
        created = Appointment.objects.get(start_time="15:00")
        self.assertEqual(created.status, Appointment.Status.CONFIRMED)
        self.assertEqual(created.processed_by, self.secretary)
        self.assertEqual(created.motif, "")

    def test_direct_appointment_on_occupied_slot_is_rejected(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="15:00",
            status=Appointment.Status.CONFIRMED,
        )
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_b.pk,
                "date": MONDAY.isoformat(),
                "start_time": "15:00",
                "motif": "conflict",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already hosts a confirmed appointment")
        self.assertEqual(
            Appointment.objects.filter(start_time="15:00").count(), 1
        )

    def test_direct_appointment_outside_opening_hours_is_rejected(self):
        self.client.force_login(self.secretary)

        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_a.pk,
                "date": MONDAY.isoformat(),
                "start_time": "17:00",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "outside the practice opening hours")
        self.assertFalse(Appointment.objects.filter(start_time="17:00").exists())

    def test_direct_appointment_in_the_past_is_rejected(self):
        past_day = open_day_from(timezone.localdate(), -1)
        self.client.force_login(self.secretary)

        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_a.pk,
                "date": past_day.isoformat(),
                "start_time": "11:00",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "cannot be scheduled in the past")
        self.assertFalse(Appointment.objects.filter(date=past_day).exists())

    def test_edit_rejects_overlap_with_a_longer_appointment(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="09:00",
            duration_minutes=60,
            status=Appointment.Status.CONFIRMED,
        )
        appointment = Appointment.objects.create(
            patient=self.file_b,
            date=MONDAY,
            start_time="10:00",
            status=Appointment.Status.CONFIRMED,
        )
        self.client.force_login(self.secretary)

        response = self.client.post(
            reverse("agenda:edit", args=[appointment.pk]),
            {
                "patient": self.file_b.pk,
                "date": MONDAY.isoformat(),
                "start_time": "09:30",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "overlaps an already confirmed appointment")
        appointment.refresh_from_db()
        self.assertEqual(appointment.start_time, time(10, 0))

    def test_confirmed_appointments_can_be_adjacent(self):
        appointment = self._pending("09:00")
        appointment.duration_minutes = 60
        appointment.save(update_fields=["duration_minutes"])
        self.client.force_login(self.secretary)

        self.client.post(reverse("agenda:confirm", args=[appointment.pk]))
        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_b.pk,
                "date": MONDAY.isoformat(),
                "start_time": "10:00",
            },
        )

        self.assertRedirects(response, reverse("agenda:view"))
        confirmed = Appointment.objects.filter(status=Appointment.Status.CONFIRMED)
        self.assertEqual(
            list(confirmed.values_list("start_time", flat=True)), [time(9), time(10)]
        )

    def test_invalid_transitions_leave_existing_state_untouched(self):
        status = Appointment.Status
        allowed = {
            "confirm": status.PENDING,
            "refuse": status.PENDING,
            "cancel": status.CONFIRMED,
        }
        self.client.force_login(self.secretary)

        for current_status in status:
            appointment = Appointment.objects.create(
                patient=self.file_a,
                date=MONDAY,
                start_time=time(10),
                status=current_status,
            )
            updated_at = appointment.updated_at
            for action, required_status in allowed.items():
                if current_status == required_status:
                    continue
                with self.subTest(status=current_status, action=action):
                    response = self.client.post(
                        reverse(f"agenda:{action}", args=[appointment.pk])
                    )
                    self.assertEqual(response.status_code, 302)
                    messages = list(get_messages(response.wsgi_request))
                    self.assertEqual(messages[-1].tags, "error")
                    appointment.refresh_from_db()
                    self.assertEqual(appointment.status, current_status)
                    self.assertIsNone(appointment.processed_by_id)
                    self.assertEqual(appointment.updated_at, updated_at)

    def test_french_overlap_error_on_direct_create(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time=time(9),
            duration_minutes=60,
            status=Appointment.Status.CONFIRMED,
        )
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_b.pk,
                "date": MONDAY.isoformat(),
                "start_time": "09:30",
            },
            HTTP_ACCEPT_LANGUAGE="fr",
        )
        self.assertContains(
            response, "Ce créneau chevauche un rendez-vous déjà confirmé."
        )

    def test_unrelated_database_errors_are_not_reported_as_schedule_conflicts(self):
        self.client.force_login(self.secretary)
        for error in (
            OperationalError("unrelated failure"), IntegrityError("constraint failure")
        ):
            with self.subTest(error=type(error).__name__):
                with patch.object(
                    services, "_validate_appointment_slot", side_effect=error
                ):
                    with self.assertRaises(type(error)):
                        self.client.post(
                            reverse("agenda:create"),
                            {
                                "patient": self.file_a.pk,
                                "date": MONDAY.isoformat(),
                                "start_time": "15:00",
                            },
                        )
                self.assertFalse(Appointment.objects.exists())

    def test_zero_duration_is_rejected_by_the_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Appointment.objects.create(
                    patient=self.file_a,
                    date=MONDAY,
                    start_time="13:30",
                    duration_minutes=0,
                    status=Appointment.Status.PENDING,
                )

    def test_doctor_only_consults_the_agenda(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("agenda:view"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-appointment-events")
        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_a.pk,
                "date": MONDAY.isoformat(),
                "start_time": "15:30",
            },
        )
        self.assertEqual(response.status_code, 403)

    # --- US-09 / US-10: personal views ------------------------------------

    def test_patient_only_sees_his_own_appointments(self):
        Appointment.objects.create(
            patient=self.file_a,
            date=MONDAY,
            start_time="09:00",
            status=Appointment.Status.CONFIRMED,
            motif="Alice motif",
        )
        Appointment.objects.create(
            patient=self.file_b,
            date=MONDAY,
            start_time="09:30",
            status=Appointment.Status.CONFIRMED,
            motif="Bruno motif",
        )
        self.client.force_login(self.patient_a)
        for language in ("en", "fr"):
            with self.subTest(language=language):
                response = self.client.get(
                    reverse("agenda:my"), HTTP_ACCEPT_LANGUAGE=language
                )
                self.assertEqual(response["Content-Language"], language)
                self.assertContains(response, "Alice motif")
                self.assertNotContains(response, "Bruno motif")
                self.assertContains(response, "data-appointment-events")

    def test_patient_cannot_open_the_cabinet_agenda(self):
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("agenda:view"))
        self.assertEqual(response.status_code, 403)

    def test_secretary_sees_pending_requests_only_in_the_queue(self):
        pending = self._pending("16:00")
        confirmed = Appointment.objects.create(
            patient=self.file_b,
            date=MONDAY,
            start_time="16:30",
            status=Appointment.Status.CONFIRMED,
        )
        self.client.force_login(self.secretary)
        response = self.client.get(reverse("agenda:requests"))
        self.assertContains(response, "4 p.m.")
        self.assertContains(response, "4:30 p.m.")
        self.assertContains(response, "data-appointment-events")
        self.assertEqual(response.status_code, 200)

    def test_patient_booking_explains_note_confidentiality_in_both_languages(self):
        self.client.force_login(self.patient_a)
        for language, label, help_text in (
            (
                "en",
                "Private note for the doctor (optional)",
                "Only you and the doctor can see this note.",
            ),
            (
                "fr",
                "Note confidentielle pour le médecin (facultative)",
                "Seuls votre médecin et vous pouvez consulter cette note.",
            ),
        ):
            with self.subTest(language=language):
                response = self.client.get(
                    reverse("agenda:slots"),
                    {"date": MONDAY.isoformat()},
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertContains(response, label)
                self.assertContains(response, help_text)
                self.assertContains(response, 'name="motif"')

    def test_doctor_can_read_private_notes_in_both_languages(self):
        appointment = self._pending(motif="Private note from Alice")
        self.client.force_login(self.doctor)

        for language, heading in (("en", "Private note"), ("fr", "Note confidentielle")):
            with self.subTest(language=language):
                response = self.client.get(
                    reverse("agenda:view"),
                    {"date": MONDAY.isoformat()},
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertContains(response, heading)
                self.assertContains(response, appointment.motif)

    def test_secretary_pages_hide_private_notes_in_both_languages(self):
        appointment = self._pending(motif="Private note from Alice")
        self.client.force_login(self.secretary)
        urls = (
            reverse("agenda:view"),
            reverse("agenda:requests"),
            reverse("agenda:create"),
            reverse("agenda:edit", args=[appointment.pk]),
        )

        for language in ("en", "fr"):
            for url in urls:
                with self.subTest(language=language, url=url):
                    response = self.client.get(
                        url, {"date": MONDAY.isoformat()}, HTTP_ACCEPT_LANGUAGE=language
                    )
                    self.assertEqual(response["Content-Language"], language)
                    self.assertNotContains(response, appointment.motif)
                    self.assertNotContains(response, 'name="motif"')

    def test_secretary_can_reschedule_without_overwriting_private_note(self):
        appointment = self._pending(motif="Original private note")
        self.client.force_login(self.secretary)
        url = reverse("agenda:edit", args=[appointment.pk])
        for language, slot, submitted_note in (
            ("en", "11:00", "Forged appointment note"),
            ("fr", "11:30", ""),
        ):
            with self.subTest(language=language):
                response = self.client.post(
                    url,
                    {
                        "patient": self.file_a.pk,
                        "date": MONDAY.isoformat(),
                        "start_time": slot,
                        "motif": submitted_note,
                    },
                    follow=True,
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertRedirects(response, reverse("agenda:view"))
                appointment.refresh_from_db()
                self.assertEqual(appointment.start_time, time.fromisoformat(slot))
                self.assertEqual(appointment.motif, "Original private note")
                self.assertNotContains(response, appointment.motif)

    def test_secretary_cannot_transfer_a_private_note_by_changing_patient(self):
        appointment = self._pending(motif="Private note from Alice")
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("agenda:edit", args=[appointment.pk]),
            {
                "patient": self.file_b.pk,
                "date": MONDAY.isoformat(),
                "start_time": "11:00",
                "motif": "",
            },
            HTTP_ACCEPT_LANGUAGE="fr",
        )
        self.assertContains(
            response, "Le patient ne peut pas être modifié pour ce rendez-vous."
        )
        self.assertNotContains(response, appointment.motif)
        appointment.refresh_from_db()
        self.assertEqual(appointment.patient_id, self.file_a.pk)
        self.assertEqual(appointment.motif, "Private note from Alice")
        self.client.force_login(self.patient_b)
        self.assertNotContains(self.client.get(reverse("agenda:my")), appointment.motif)

    def test_secretary_cannot_reassign_a_patient_request_with_a_blank_note(self):
        for start_time, status, language, message in (
            (
                "10:30",
                Appointment.Status.PENDING,
                "en",
                "The patient cannot be changed for this appointment.",
            ),
            (
                "11:30",
                Appointment.Status.CONFIRMED,
                "fr",
                "Le patient ne peut pas être modifié pour ce rendez-vous.",
            ),
        ):
            with self.subTest(status=status):
                self.client.force_login(self.patient_a)
                response = self.client.post(
                    reverse("agenda:slot_request"),
                    {"date": MONDAY.isoformat(), "start_time": start_time, "motif": ""},
                )
                self.assertRedirects(response, reverse("agenda:my"))
                appointment = Appointment.objects.get(start_time=start_time)
                self.client.force_login(self.secretary)
                if status == Appointment.Status.CONFIRMED:
                    self.client.post(reverse("agenda:confirm", args=[appointment.pk]))
                    appointment.refresh_from_db()
                self.assertEqual(appointment.status, status)
                previous_update = appointment.updated_at

                response = self.client.post(
                    reverse("agenda:edit", args=[appointment.pk]),
                    {
                        "patient": self.file_b.pk,
                        "date": (MONDAY + timedelta(days=1)).isoformat(),
                        "start_time": "12:00",
                        "requested_by": "",
                        "motif": "",
                    },
                    HTTP_ACCEPT_LANGUAGE=language,
                )
                self.assertContains(response, message)
                appointment.refresh_from_db()
                self.assertEqual(appointment.patient_id, self.file_a.pk)
                self.assertEqual(appointment.requested_by_id, self.patient_a.pk)
                self.assertEqual(appointment.motif, "")
                self.assertEqual(appointment.status, status)
                self.assertEqual(appointment.date, MONDAY)
                self.assertEqual(appointment.start_time, time.fromisoformat(start_time))
                self.assertEqual(appointment.updated_at, previous_update)

                self.client.force_login(self.patient_a)
                response = self.client.get(reverse("agenda:my"))
                self.assertIn(appointment, response.context["appointments"])
                self.client.force_login(self.patient_b)
                response = self.client.get(reverse("agenda:my"))
                self.assertNotIn(appointment, response.context["appointments"])

    def test_patient_request_remains_protected_after_requester_role_changes(self):
        appointment = self._pending()
        appointment.requested_by = self.patient_a
        appointment.save(update_fields=["requested_by"])
        User.objects.filter(pk=self.patient_a.pk).update(role=User.Role.DOCTOR)
        self.client.force_login(self.secretary)

        response = self.client.post(
            reverse("agenda:edit", args=[appointment.pk]),
            {
                "patient": self.file_b.pk,
                "date": MONDAY.isoformat(),
                "start_time": "11:00",
            },
        )
        self.assertContains(
            response, "The patient cannot be changed for this appointment."
        )
        appointment.refresh_from_db()
        self.assertEqual(appointment.patient_id, self.file_a.pk)
        self.assertEqual(appointment.requested_by_id, self.patient_a.pk)

    def test_secretary_can_reassign_a_staff_created_appointment_without_a_note(self):
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("agenda:create"),
            {
                "patient": self.file_a.pk,
                "date": MONDAY.isoformat(),
                "start_time": "10:30",
            },
        )
        self.assertRedirects(response, reverse("agenda:view"))
        appointment = Appointment.objects.get()
        response = self.client.post(
            reverse("agenda:edit", args=[appointment.pk]),
            {
                "patient": self.file_b.pk,
                "date": MONDAY.isoformat(),
                "start_time": "11:00",
            },
        )
        self.assertRedirects(response, reverse("agenda:view"))
        appointment.refresh_from_db()
        self.assertEqual(appointment.patient_id, self.file_b.pk)
        self.assertEqual(appointment.status, Appointment.Status.CONFIRMED)
        self.assertIsNone(appointment.requested_by_id)

    def test_patient_cannot_read_note_from_a_previous_requester(self):
        appointment = self._pending(
            patient=self.file_b, motif="Private note from a previous requester"
        )
        appointment.requested_by = self.patient_a
        appointment.save(update_fields=["requested_by"])
        self.client.force_login(self.patient_b)
        response = self.client.get(reverse("agenda:my"))
        self.assertContains(response, "10:30")
        self.assertNotContains(response, appointment.motif)

    def test_admin_cannot_read_private_appointment_notes_in_either_language(self):
        appointment = self._pending(motif="Private note from Alice")
        self.admin.is_superuser = True
        self.admin.save(update_fields=["is_superuser"])
        self.client.force_login(self.admin)
        urls = (
            reverse("agenda:view"),
            reverse("agenda:requests"),
            reverse("agenda:my"),
            reverse("agenda:edit", args=[appointment.pk]),
        )
        for language in ("en", "fr"):
            for url in urls:
                with self.subTest(language=language, url=url):
                    response = self.client.get(
                        url, {"date": MONDAY.isoformat()}, HTTP_ACCEPT_LANGUAGE=language
                    )
                    self.assertNotContains(response, appointment.motif, status_code=403)


class DirectAppointmentFormQueryTests(TestCase):
    def test_direct_appointment_form_loads_patient_labels_with_bounded_queries(self):
        secretary = User.objects.create_user(username="appointment-secretary", role=User.Role.SECRETARY)
        account = User.objects.create_user(username="unnamed-patient", role=User.Role.PATIENT)
        patient = Patient.objects.create(user=account, medical_notes="Private clinical note")
        self.client.force_login(secretary)
        url = reverse("agenda:create")
        with self.assertNumQueries(3):
            small = self.client.get(url, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(small, "New appointment")
        username_option = f'<option value="{patient.pk}">unnamed-patient</option>'
        self.assertContains(small, username_option, html=True)

        for index in range(6):
            user = User.objects.create_user(username=f"agenda-patient-{index}", role=User.Role.PATIENT)
            Patient.objects.create(user=user)
        named = Patient.objects.create(first_name="Bruno", last_name="Bernard")
        with self.assertNumQueries(3):
            large = self.client.get(url, HTTP_ACCEPT_LANGUAGE="fr")
        self.assertContains(large, "Nouveau rendez-vous")
        self.assertContains(large, username_option, html=True)
        self.assertContains(large, f'<option value="{named.pk}">BERNARD Bruno</option>', html=True)
        self.assertContains(large, "agenda-patient-5")
        self.assertNotContains(large, "Private clinical note")

        doctor = User.objects.create_user(username="appointment-doctor", role=User.Role.DOCTOR)
        admin = User.objects.create_user(username="appointment-admin", role=User.Role.ADMIN)
        for user in (doctor, account, admin):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403)


class ConcurrentAppointmentTests(TransactionTestCase):
    def setUp(self):
        self.secretary = User.objects.create_user(
            username="concurrent_sec",
            password="Pass!2026sec",
            role=User.Role.SECRETARY,
        )
        first_user = User.objects.create_user(
            username="concurrent_a",
            password="Pass!2026a",
            role=User.Role.PATIENT,
        )
        second_user = User.objects.create_user(
            username="concurrent_b",
            password="Pass!2026b",
            role=User.Role.PATIENT,
        )
        self.first_patient = Patient.objects.create(
            user=first_user,
            first_name="Concurrent",
            last_name="One",
        )
        self.second_patient = Patient.objects.create(
            user=second_user,
            first_name="Concurrent",
            last_name="Two",
        )
        self.day = open_day_from(timezone.localdate(), 1)
        self.first_client = Client()
        self.second_client = Client()
        self.first_client.force_login(self.secretary)
        self.second_client.force_login(self.secretary)

    def _create_or_edit(self, patient, start_time, appointment=None):
        url = (
            reverse("agenda:edit", args=[appointment.pk])
            if appointment
            else reverse("agenda:create")
        )
        return url, {
            "patient": patient.pk,
            "date": self.day.isoformat(),
            "start_time": start_time,
        }

    def _assert_error(self, response, error):
        if response.status_code == 302:
            messages = list(get_messages(response.wsgi_request))
            self.assertEqual(messages[-1].tags, "error")
            self.assertIn(error, messages[-1].message)
        else:
            self.assertContains(response, error)

    @contextmanager
    def _fail_fast_on_sqlite_lock(self):
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA busy_timeout")
            previous_timeout = cursor.fetchone()[0]
            cursor.execute("PRAGMA busy_timeout = 0")
        try:
            yield
        finally:
            with connection.cursor() as cursor:
                cursor.execute(f"PRAGMA busy_timeout = {previous_timeout}")

    def _race(
        self, first, second, conflict=None, language="en", *, wait_for_writer=False
    ):
        locked = Event()
        release = Event()
        test_thread = current_thread()
        serialized_write = services._serialized_schedule_write
        fail_fast = not wait_for_writer or connection.is_in_memory_db()

        @contextmanager
        def pause_first_writer():
            is_first_request = current_thread() is not test_thread
            if not is_first_request and not fail_fast:
                release.set()
            with serialized_write():
                if is_first_request:
                    locked.set()
                    if not release.wait(5):
                        raise TimeoutError("The competing request did not finish.")
                yield

        def post_first():
            try:
                return self.first_client.post(*first)
            finally:
                connections.close_all()

        with patch.object(services, "_serialized_schedule_write", pause_first_writer):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(post_first)
                try:
                    self.assertTrue(
                        locked.wait(5), "The first write lock was not acquired."
                    )
                    contention_mode = (
                        self._fail_fast_on_sqlite_lock() if fail_fast else nullcontext()
                    )
                    with contention_mode:
                        response = self.second_client.post(
                            *second, HTTP_ACCEPT_LANGUAGE=language
                        )
                finally:
                    release.set()
                self.assertEqual(future.result(timeout=5).status_code, 302)

        busy_message = {
            "en": "The appointment could not be saved because the schedule changed.",
            "fr": "Le rendez-vous n’a pas pu être enregistré, car le planning a changé.",
        }
        if fail_fast:
            self._assert_error(response, busy_message[language])
            response = self.second_client.post(*second)
        if conflict is not None:
            self._assert_error(response, conflict)
        return response

    def test_concurrent_creates_keep_one_booking(self):
        self._race(
            self._create_or_edit(self.first_patient, "09:00"),
            self._create_or_edit(self.second_patient, "09:00"),
            "overlaps an already confirmed appointment",
            language="fr",
        )
        self.assertEqual(Appointment.objects.get().patient, self.first_patient)

    def test_concurrent_create_and_confirm_cannot_overlap(self):
        pending = Appointment.objects.create(
            patient=self.first_patient,
            date=self.day,
            start_time=time(9),
            duration_minutes=60,
        )
        self._race(
            self._create_or_edit(self.second_patient, "09:30"),
            (reverse("agenda:confirm", args=[pending.pk]), {}),
            "overlaps an already confirmed appointment",
        )
        pending.refresh_from_db()
        self.assertEqual(pending.status, Appointment.Status.PENDING)
        self.assertEqual(
            Appointment.objects.get(status=Appointment.Status.CONFIRMED).start_time,
            time(9, 30),
        )

    def test_patient_request_racing_confirmation_cannot_use_the_occupied_slot(self):
        competing = Appointment.objects.create(
            patient=self.first_patient,
            date=self.day,
            start_time=time(9),
            duration_minutes=60,
        )
        requester = User.objects.create_user(
            username="unlinked_requester", role=User.Role.PATIENT
        )
        self.second_client.force_login(requester)

        response = self._race(
            (reverse("agenda:confirm", args=[competing.pk]), {}),
            (
                reverse("agenda:slot_request"),
                {
                    "date": self.day.isoformat(),
                    "start_time": "09:30",
                    "motif": "Private note",
                },
            ),
            "This slot is no longer available",
            wait_for_writer=True,
        )

        self.assertRedirects(response, reverse("agenda:slots"))
        competing.refresh_from_db()
        self.assertEqual(competing.status, Appointment.Status.CONFIRMED)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertFalse(Patient.objects.filter(user=requester).exists())

    def test_concurrent_patient_requests_can_share_a_free_slot(self):
        first_user = self.first_patient.user
        second_user = User.objects.create_user(
            username="new_concurrent_requester",
            first_name="New",
            last_name="Requester",
            role=User.Role.PATIENT,
        )
        self.first_client.force_login(first_user)
        self.second_client.force_login(second_user)
        url = reverse("agenda:slot_request")
        slot = {"date": self.day.isoformat(), "start_time": "11:00"}

        response = self._race(
            (url, {**slot, "motif": "First private note"}),
            (url, {**slot, "motif": "Second private note"}),
            wait_for_writer=True,
        )

        self.assertRedirects(response, reverse("agenda:my"))
        self.assertEqual(Appointment.objects.count(), 2)
        for requester, note in (
            (first_user, "First private note"),
            (second_user, "Second private note"),
        ):
            with self.subTest(requester=requester.pk):
                appointment = Appointment.objects.get(requested_by=requester)
                self.assertEqual(appointment.patient.user_id, requester.pk)
                self.assertEqual(appointment.status, Appointment.Status.PENDING)
                self.assertEqual(appointment.motif, note)
                self.assertEqual(appointment.date, self.day)
                self.assertEqual(appointment.start_time, time(11))
        self.assertTrue(services.is_slot_available(self.day, time(11)))

    def test_concurrent_submissions_by_one_patient_keep_one_pending_request(self):
        requester = User.objects.create_user(username="repeat_requester", role=User.Role.PATIENT)
        self.first_client.force_login(requester)
        self.second_client.force_login(requester)
        url = reverse("agenda:slot_request")
        slot = {"date": self.day.isoformat(), "start_time": "11:00"}

        response = self._race(
            (url, {**slot, "motif": "Original private note"}),
            (url, {**slot, "motif": "Competing private note"}),
            "You already have a pending request for this appointment slot.",
            wait_for_writer=True,
        )

        self.assertRedirects(response, reverse("agenda:slots"))
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.patient.user_id, requester.pk)
        self.assertEqual(appointment.requested_by_id, requester.pk)
        self.assertEqual(appointment.status, Appointment.Status.PENDING)
        self.assertEqual(appointment.motif, "Original private note")
        self.assertTrue(services.is_slot_available(self.day, time(11)))
    def test_concurrent_edit_cannot_restore_cancelled_booking(self):
        booking = Appointment.objects.create(
            patient=self.first_patient,
            date=self.day,
            start_time=time(9),
            status=Appointment.Status.CONFIRMED,
        )
        self._race(
            (reverse("agenda:cancel", args=[booking.pk]), {}),
            self._create_or_edit(self.first_patient, "09:30", appointment=booking),
            "Only pending or confirmed appointments can be edited.",
        )
        booking.refresh_from_db()
        self.assertEqual(booking.status, Appointment.Status.CANCELLED)
        self.assertEqual(booking.start_time, time(9))

    def test_concurrent_confirm_and_refuse_process_request_once(self):
        pending = Appointment.objects.create(
            patient=self.first_patient, date=self.day, start_time=time(9)
        )
        self._race(
            (reverse("agenda:refuse", args=[pending.pk]), {}),
            (reverse("agenda:confirm", args=[pending.pk]), {}),
            "This request has already been processed.",
        )
        pending.refresh_from_db()
        self.assertEqual(pending.status, Appointment.Status.REFUSED)
        self.assertEqual(pending.processed_by, self.secretary)

    def test_concurrent_overlapping_confirmations_keep_one_slot(self):
        first = Appointment.objects.create(
            patient=self.first_patient,
            date=self.day,
            start_time=time(9),
            duration_minutes=60,
        )
        second = Appointment.objects.create(
            patient=self.second_patient, date=self.day, start_time=time(9, 30)
        )
        self._race(
            (reverse("agenda:confirm", args=[first.pk]), {}),
            (reverse("agenda:confirm", args=[second.pk]), {}),
            "overlaps an already confirmed appointment",
        )
        self.assertEqual(
            Appointment.objects.get(status=Appointment.Status.CONFIRMED).pk,
            first.pk,
        )
