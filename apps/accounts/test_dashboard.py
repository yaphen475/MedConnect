from datetime import date, datetime, time, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.agenda.models import Appointment
from apps.patients.models import Patient


class DashboardTests(TestCase):
    now = datetime(2026, 7, 12, 22, 30, tzinfo=datetime_timezone.utc)
    today = date(2026, 7, 13)
    tomorrow = today + timedelta(days=1)

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username="admin", role=User.Role.ADMIN)
        cls.doctor = User.objects.create_user(username="doctor", role=User.Role.DOCTOR)
        cls.secretary = User.objects.create_user(
            username="secretary", role=User.Role.SECRETARY
        )
        cls.patient_user = User.objects.create_user(
            username="patient", role=User.Role.PATIENT
        )
        cls.patient = Patient.objects.create(
            user=cls.patient_user, first_name="Camille", last_name="Martin"
        )

    def get_dashboard(self):
        with timezone.override(datetime_timezone.utc), patch(
            "apps.accounts.dashboard.timezone.now", return_value=self.now
        ):
            return self.client.get(reverse("accounts:dashboard"))

    def book(self, day, start_time, status=Appointment.Status.CONFIRMED, **fields):
        fields.setdefault("patient", self.patient)
        return Appointment.objects.create(
            date=day, start_time=start_time, status=status, **fields
        )

    def test_doctor_counts_all_future_confirmed_appointments_and_previews_first_five(self):
        later = [
            self.book(self.tomorrow, time(hour)) for hour in (14, 13, 12, 11, 10, 9)
        ]
        today = self.book(self.today, time(9))
        self.book(self.today, time(0, 30))
        self.book(self.today, time(0))
        self.book(self.today - timedelta(days=1), time(23))
        self.book(self.tomorrow, time(8), Appointment.Status.PENDING)
        self.book(self.tomorrow, time(8, 30), Appointment.Status.CANCELLED)
        self.client.force_login(self.doctor)

        with self.assertNumQueries(4):
            response = self.get_dashboard()

        overview = response.context["overview"]
        self.assertEqual(overview["future_count"], 7)
        self.assertEqual(
            list(overview["upcoming_appointments"]), [today, *reversed(later[-4:])]
        )
        self.assertContains(response, "MARTIN Camille", count=5)
        self.assertContains(response, 'datetime="2026-07-13T09:00:00"')
        self.assertNotContains(response, 'datetime="2026-07-13T00:30:00"')
        self.assertContains(
            response, f'class="btn btn-primary" href="{reverse("agenda:view")}"'
        )
        self.assertContains(
            response, f'class="btn btn-outline-primary" href="{reverse("dossiers:reports")}"'
        )
        self.assertNotContains(response, reverse("agenda:requests"))

    def test_secretary_sees_pending_count_and_separate_paris_day_lists_without_notes(self):
        later = self.book(self.tomorrow, time(11), motif="Confidential tomorrow")
        first_tomorrow = self.book(self.tomorrow, time(10))
        self.book(self.today - timedelta(days=1), time(23), motif="Past visit")
        late_today = self.book(self.today, time(9), motif="Confidential today")
        unnamed_user = User.objects.create_user(username="unnamed", role=User.Role.PATIENT)
        unnamed_patient = Patient.objects.create(user=unnamed_user)
        early_today = self.book(self.today, time(0), patient=unnamed_patient)
        self.book(self.today, time(8), Appointment.Status.REFUSED)
        self.book(
            self.today, time(10), Appointment.Status.PENDING, motif="Confidential pending"
        )
        self.book(self.tomorrow, time(8), Appointment.Status.PENDING)
        self.client.force_login(self.secretary)

        with CaptureQueriesContext(connection) as queries:
            response = self.get_dashboard()

        self.assertEqual(len(queries), 5)
        for query in queries:
            self.assertNotIn('"motif"', query["sql"])
            self.assertNotIn('"medical_notes"', query["sql"])
        overview = response.context["overview"]
        self.assertEqual(overview["pending_count"], 2)
        self.assertEqual(list(overview["today_appointments"]), [early_today, late_today])
        self.assertEqual(list(overview["upcoming_appointments"]), [first_tomorrow, later])
        self.assertContains(response, "unnamed")
        self.assertNotContains(response, "Confidential")
        self.assertContains(
            response, f'class="btn btn-primary" href="{reverse("agenda:requests")}"'
        )
        self.assertContains(
            response, f'class="btn btn-outline-primary" href="{reverse("agenda:view")}"'
        )
        self.assertNotContains(response, reverse("dossiers:reports"))

    def test_patient_sees_only_own_file_and_recent_requests_in_submission_order(self):
        other_user = User.objects.create_user(username="other", role=User.Role.PATIENT)
        other_patient = Patient.objects.create(user=other_user, first_name="OtherPatient")
        self.book(self.today, time(8), patient=other_patient)
        self.book(
            self.today, time(7), Appointment.Status.PENDING, patient=other_patient,
            requested_by=self.patient_user, motif="Other patient private request",
        )
        next_appointment = self.book(self.today, time(9))
        self.book(self.today, time(0))
        requested = {"requested_by": self.patient_user}
        older_pending = self.book(self.today, time(10), Appointment.Status.PENDING, **requested)
        older_request = self.book(self.tomorrow, time(16), Appointment.Status.REFUSED, **requested)
        pending = self.book(self.tomorrow, time(15), Appointment.Status.PENDING, **requested)
        confirmed = self.book(self.tomorrow, time(14), **requested)
        refused = self.book(self.tomorrow, time(13), Appointment.Status.REFUSED, **requested)
        cancelled = self.book(self.tomorrow, time(12), Appointment.Status.CANCELLED, **requested)
        newest = self.book(self.today, time(11), Appointment.Status.PENDING)
        Appointment.objects.filter(pk__in=[newest.pk, cancelled.pk, refused.pk]).update(
            created_at=self.now + timedelta(days=1)
        )
        Appointment.objects.filter(pk__in=[pending.pk, confirmed.pk]).update(created_at=self.now)
        Appointment.objects.filter(pk__in=[older_pending.pk, older_request.pk]).update(
            created_at=self.now - timedelta(days=1)
        )
        self.client.force_login(self.patient_user)

        with self.assertNumQueries(5):
            response = self.get_dashboard()

        overview = response.context["overview"]
        self.assertEqual(overview["next_appointment"], next_appointment)
        self.assertEqual(overview["pending_count"], 3)
        self.assertEqual(
            list(overview["recent_requests"]), [newest, cancelled, refused, confirmed, pending]
        )
        for status in ("Pending", "Confirmed", "Refused", "Cancelled"):
            self.assertContains(response, f">{status}</span>")
        for private_value in (
            "OtherPatient",
            "Other patient private request",
            "2026-07-13T08:00:00",
            "2026-07-13T07:00:00",
        ):
            self.assertNotContains(response, private_value)
        self.assertNotContains(response, f'href="{reverse("agenda:view")}"')

    def test_admin_counts_accounts_by_status_and_role_without_accessing_medical_data(self):
        self.secretary.is_active = False
        self.secretary.save(update_fields=["is_active"])
        User.objects.create_user(
            username="inactive_doctor", role=User.Role.DOCTOR, is_active=False
        )
        self.book(self.tomorrow, time(9), motif="Confidential appointment")
        self.client.force_login(self.admin)

        with CaptureQueriesContext(connection) as queries:
            response = self.get_dashboard()

        self.assertEqual(len(queries), 3)
        for query in queries:
            for table_prefix in ("agenda", "patients", "dossiers", "messaging"):
                self.assertNotIn(f'"{table_prefix}_', query["sql"])
        overview = response.context["overview"]
        self.assertEqual(overview["active_count"], 3)
        self.assertEqual(overview["inactive_count"], 2)
        self.assertEqual(
            dict(overview["role_counts"]),
            {"Technical administrator": 1, "Doctor": 2, "Medical secretary": 1, "Patient": 1},
        )
        self.assertContains(
            response, f'class="btn btn-primary" href="{reverse("accounts:users")}"'
        )
        self.assertNotContains(response, "Confidential appointment")
        self.assertNotContains(response, "MARTIN Camille")
        for name in (
            "agenda:view", "patients:list", "dossiers:reports",
            "dossiers:prescriptions", "messaging:inbox",
        ):
            with self.subTest(module=name):
                url = reverse(name)
                self.assertNotContains(response, f'href="{url}"')
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_empty_appointment_overviews(self):
        unlinked_user = User.objects.create_user(username="unlinked", role=User.Role.PATIENT)
        cases = (
            (self.doctor, "future_count", ("No upcoming confirmed appointments.",)),
            (self.secretary, "pending_count", (
                "No confirmed appointments today.", "No upcoming confirmed appointments.",
            )),
            (self.patient_user, "pending_count", (
                "No upcoming confirmed appointments.", "No recent appointment requests.",
            )),
            (unlinked_user, "pending_count", (
                "No upcoming confirmed appointments.", "No recent appointment requests.",
            )),
        )
        for user, count, labels in cases:
            with self.subTest(role=user.role, user=user.username):
                self.client.force_login(user)
                response = self.get_dashboard()
                self.assertEqual(response.context["overview"][count], 0)
                for label in labels:
                    self.assertContains(response, label)

    def test_admin_includes_roles_with_no_accounts(self):
        User.objects.exclude(pk=self.admin.pk).delete()
        self.client.force_login(self.admin)

        overview = self.get_dashboard().context["overview"]

        self.assertEqual(overview["active_count"], 1)
        self.assertEqual(overview["inactive_count"], 0)
        self.assertEqual(dict(overview["role_counts"])["Doctor"], 0)

    def test_dashboards_use_english_and_french_labels(self):
        self.book(self.today, time(10), Appointment.Status.PENDING, requested_by=self.patient_user)
        cases = (
            (self.doctor, ("Future confirmed appointments",), ("Rendez-vous confirmés à venir",)),
            (self.secretary, ("Today's confirmed appointments",), ("Rendez-vous confirmés aujourd’hui",)),
            (self.patient_user, ("Recent appointment requests", ">Pending</span>", "July 13, 2026"),
             ("Demandes de rendez-vous récentes", ">En attente</span>", "13 juillet 2026")),
            (self.admin, ("Accounts by role", "Inactive user accounts"),
             ("Comptes par rôle", "Comptes utilisateurs inactifs")),
        )
        for user, english, french in cases:
            self.client.force_login(user)
            for language, labels in (("en", english), ("fr", french)):
                with self.subTest(role=user.role, language=language):
                    self.client.cookies["django_language"] = language
                    response = self.get_dashboard()
                    greeting = "Welcome back" if language == "en" else "Content de vous revoir"
                    self.assertContains(response, f"{greeting}, {user.username}")
                    for label in labels:
                        self.assertContains(response, label)
