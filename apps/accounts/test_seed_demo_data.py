import os
import re
import secrets
from datetime import datetime, time, timedelta, timezone as datetime_timezone
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.agenda import services as agenda
from apps.agenda.models import Appointment
from apps.dossiers.models import MedicalReport, Prescription, PrescriptionItem
from apps.messaging.models import Conversation, Message
from apps.patients.models import Patient


@override_settings(DEBUG=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SeedDemoDataTests(TestCase):
    now = datetime(2026, 7, 13, 10, tzinfo=datetime_timezone.utc)
    models = (User, Patient, Appointment, MedicalReport, Prescription, PrescriptionItem, Conversation, Message)

    def setUp(self):
        self.password = secrets.token_urlsafe(24)

    def seed(self, now=None):
        with patch.dict(os.environ, {"MEDCONNECT_DEMO_PASSWORD": self.password}), patch(
            "apps.accounts.management.commands.seed_demo_data.timezone.now", return_value=now or self.now
        ):
            call_command("seed_demo_data", stdout=StringIO())

    def snapshot(self):
        return [list(model.objects.order_by("pk").values()) for model in self.models]

    def test_seed_creates_complete_dataset_with_valid_accounts_and_slots(self):
        self.seed()
        self.assertEqual([model.objects.count() for model in self.models], [7, 24, 52, 20, 15, 15, 9, 63])
        linked = Patient.objects.filter(user__isnull=False).select_related("user")
        self.assertSetEqual(
            {patient.user.username for patient in linked},
            {"patient_demo", "patient_avery_demo", "patient_morgan_demo", "patient_lucas_demo"},
        )
        self.assertEqual(linked.get(user__username="patient_demo").full_name, "Emma Laurent")
        self.assertTrue(all(patient.user.check_password(self.password) for patient in linked))
        self.assertEqual(Patient.objects.filter(
            email__endswith=".example", phone__startswith="02 61 91 ", social_security_number=""
        ).count(), 24)
        today = timezone.localdate(self.now)
        by_status = Appointment.objects
        confirmed = by_status.filter(status=Appointment.Status.CONFIRMED)
        pending = list(by_status.filter(status=Appointment.Status.PENDING).select_related("patient"))
        self.assertEqual(confirmed.filter(date=today).count(), 3)
        self.assertEqual(confirmed.filter(date__lt=today).count(), 24)
        self.assertEqual(confirmed.filter(date__gt=today).count(), 8)
        self.assertGreaterEqual(confirmed.latest("date").date, today + timedelta(days=27))
        self.assertEqual(by_status.filter(status=Appointment.Status.REFUSED).count(), 4)
        self.assertEqual(by_status.filter(status=Appointment.Status.CANCELLED).count(), 4)
        self.assertEqual(len(set(confirmed.values_list("date", "start_time"))), confirmed.count())
        for appointment in by_status.select_related("patient", "processed_by"):
            self.assertIn(appointment.start_time, agenda.practice_slots(appointment.date))
            self.assertEqual(appointment.duration_minutes, agenda.SLOT_MINUTES)
            self.assertEqual(appointment.patient.user_id, appointment.requested_by_id)
            self.assertLessEqual(appointment.created_at, appointment.updated_at)
            self.assertLess(timezone.localdate(appointment.updated_at), appointment.date)
            self.assertLessEqual(appointment.date, today + timedelta(days=30))
            self.assertGreaterEqual(appointment.date, today - timedelta(days=90))
            if appointment.status == Appointment.Status.PENDING:
                self.assertIsNone(appointment.processed_by)
            else:
                self.assertEqual(appointment.processed_by.role, User.Role.SECRETARY)
        self.assertEqual(len(pending), 9)
        first_date, first_time = pending[0].date, pending[0].start_time
        competing = [row.patient_id for row in pending if (row.date, row.start_time) == (first_date, first_time)]
        self.assertGreaterEqual(len(set(competing)), 2)
        self.assertEqual(len(competing), len(set(competing)))
        with patch("apps.agenda.services.timezone.now", return_value=self.now):
            self.assertIn(first_time, agenda.available_slots(first_date))
            self.assertGreater(len(agenda.available_slots(first_date)), 2)

    def test_reports_prescriptions_and_messages_match_the_episodes(self):
        self.seed()
        doctor = User.objects.get(username="doctor_demo")
        voided = MedicalReport.objects.get(voided_at__isnull=False)
        self.assertEqual(voided.voided_by, doctor)
        self.assertIn("corrected timeline", voided.void_reason)
        self.assertGreater(voided.voided_at, voided.created_at)
        confirmed_by_patient = set(Appointment.objects.filter(
            status=Appointment.Status.CONFIRMED
        ).values_list("patient_id", "date"))
        active_by_patient = set(MedicalReport.objects.filter(
            voided_at__isnull=True
        ).values_list("patient_id", "consultation_date"))
        self.assertEqual(len(active_by_patient), 19)
        self.assertTrue(active_by_patient <= confirmed_by_patient)
        self.assertEqual(MedicalReport.objects.exclude(author=doctor).count(), 0)
        self.assertEqual(Prescription.objects.exclude(author=doctor).count(), 0)
        self.assertTrue(set(Prescription.objects.values_list("patient_id", "issued_date")) <= active_by_patient)
        self.assertFalse(PrescriptionItem.objects.exclude(dosage="", instructions="").exists())
        emma = Patient.objects.get(user__username="patient_demo")
        report = emma.medical_reports.get()
        prescription = emma.prescriptions.get()
        self.assertEqual(report.title, "Seasonal rhinitis review")
        self.assertEqual(prescription.issued_date, report.consultation_date)
        self.assertEqual(prescription.items.get().medication, "Sterile saline nasal spray")
        self.assertTrue(emma.appointments.filter(motif="Seasonal allergy follow-up").exists())
        thread = Conversation.objects.get(participants=emma.user, pk__in=doctor.conversations.values("pk"))
        self.assertTrue(thread.messages.filter(body__icontains="saline spray").exists())
        self.assertGreater(timezone.localdate(thread.created_at), report.consultation_date)

        for conversation in Conversation.objects.prefetch_related("participants", "messages"):
            participants = set(conversation.participants.all())
            self.assertEqual(len(participants), 2)
            self.assertNotIn(User.Role.ADMIN, {user.role for user in participants})
            self.assertNotEqual({user.role for user in participants}, {User.Role.PATIENT})
            messages = list(conversation.messages.all())
            self.assertEqual(len(messages), 7)
            self.assertEqual({message.sender for message in messages}, participants)
            self.assertEqual([message.pk for message in messages], sorted(message.pk for message in messages))
            self.assertEqual([message.read_at is None for message in messages], [False] * 5 + [True] * 2)
            self.assertEqual(conversation.created_at, messages[0].sent_at)
            self.assertEqual(conversation.updated_at, messages[-1].sent_at)
            for message in messages:
                self.assertLess(message.sent_at, self.now)
                if message.read_at:
                    self.assertLess(message.sent_at, message.read_at)

    def test_seeded_user_facing_fields_have_no_placeholder_language(self):
        self.seed()
        forbidden = re.compile(r"\b(?:demo(?:nstration)?|test|sample|example|fake|placeholder|lorem ipsum)\b", re.I)
        fields = (
            (Patient, ("first_name", "last_name", "address", "administrative_notes", "medical_notes")),
            (Appointment, ("motif",)),
            (MedicalReport, ("title", "content", "void_reason")),
            (Prescription, ("title", "notes")),
            (PrescriptionItem, ("medication", "dosage", "instructions")),
            (Message, ("body",)),
        )
        for model, names in fields:
            for row in model.objects.values_list(*names):
                for text in row:
                    self.assertNotRegex(text, forbidden)

    def test_fresh_dataset_is_reproducible_with_relative_weekend_dates(self):
        weekend = self.now + timedelta(days=5)
        with transaction.atomic():
            self.seed(weekend)
            original = self.snapshot()[1:]
            transaction.set_rollback(True)
        self.seed(weekend)
        self.assertEqual(self.snapshot()[1:], original)
        today = timezone.localdate(weekend)
        self.assertFalse(Appointment.objects.filter(date=today).exists())
        self.assertEqual(Appointment.objects.filter(date=today + timedelta(days=2), status=Appointment.Status.CONFIRMED).count(), 4)

    def test_later_seed_leaves_dates_documents_and_password_hashes_unchanged(self):
        self.seed()
        rows = self.snapshot()
        self.password = secrets.token_urlsafe(24)
        self.seed(self.now + timedelta(days=7))
        self.assertEqual(self.snapshot(), rows)

    def test_seed_preserves_existing_profiles_and_history_and_avoids_booking_collisions(self):
        patient_user = User.objects.create_user(username="patient_demo", role=User.Role.PATIENT)
        patient = Patient.objects.create(user=patient_user, first_name="Alice", last_name="Renaud")
        unrelated = Patient.objects.create(first_name="Yves", last_name="Delmas")
        tomorrow = timezone.localdate(self.now) + timedelta(days=1)
        appointment = Appointment.objects.create(
            patient=unrelated, date=tomorrow, start_time=time(10),
            status=Appointment.Status.CONFIRMED, duration_minutes=120,
        )
        doctor = User.objects.create_user(username="doctor_demo", role=User.Role.DOCTOR)
        report = MedicalReport.objects.create(
            author=doctor, patient=unrelated, consultation_date=tomorrow, title="Administrative follow-up"
        )
        thread, _ = Conversation.direct(doctor, patient_user)
        message = Message.objects.create(conversation=thread, sender=patient_user, body="Please confirm the reception hours.")
        existing = (patient_user, patient, unrelated, appointment, doctor, report, thread, message)
        snapshots = [type(record).objects.values().get(pk=record.pk) for record in existing]

        self.seed()

        for record, original in zip(existing, snapshots):
            self.assertEqual(type(record).objects.values().get(pk=record.pk), original)
        self.assertEqual(thread.messages.count(), 8)
        self.assertFalse(Appointment.objects.filter(
            date=tomorrow, status=Appointment.Status.CONFIRMED, start_time__gt=time(10), start_time__lt=time(12)
        ).exists())

    def test_populated_dashboards_and_document_visibility(self):
        self.seed()
        checks = {
            "admin_demo": "active_count",
            "doctor_demo": "upcoming_appointments",
            "secretary_demo": "pending_count",
            "patient_demo": "next_appointment",
        }
        with patch("apps.accounts.dashboard.timezone.now", return_value=self.now):
            for username, field in checks.items():
                with self.subTest(username=username):
                    self.client.force_login(User.objects.get(username=username))
                    response = self.client.get(reverse("accounts:dashboard"))
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.context["overview"][field])

        report_url = reverse("dossiers:reports")
        prescription_url = reverse("dossiers:prescriptions")
        inbox_url = reverse("messaging:inbox")
        self.client.force_login(User.objects.get(username="patient_demo"))
        self.assertContains(self.client.get(report_url), "Seasonal rhinitis review")
        self.assertNotContains(self.client.get(report_url), "Recurrent headache assessment")
        self.assertContains(self.client.get(prescription_url), "Sterile saline nasal spray")
        self.assertNotContains(self.client.get(prescription_url), "Headache diary")
        self.assertContains(self.client.get(inbox_url), "I will keep the current appointment.")
        self.client.force_login(User.objects.get(username="patient_avery_demo"))
        self.assertContains(self.client.get(report_url), "Recurrent headache assessment")
        self.assertNotContains(self.client.get(report_url), "initial entry")
        self.assertNotContains(self.client.get(report_url), "Seasonal rhinitis review")
        with self.settings(DEBUG=False):
            for username, paths in (
                ("secretary_demo", (report_url, prescription_url)),
                ("admin_demo", (report_url, prescription_url, inbox_url)),
            ):
                self.client.force_login(User.objects.get(username=username))
                for path in paths:
                    self.assertEqual(self.client.get(path).status_code, 403)

    def test_seed_requires_debug_and_a_password_and_rejects_account_collisions(self):
        with self.settings(DEBUG=False), self.assertRaisesMessage(CommandError, "DEBUG=True"):
            self.seed()
        with patch.dict(os.environ, {"MEDCONNECT_DEMO_PASSWORD": ""}):
            with self.assertRaisesMessage(CommandError, "Set MEDCONNECT_DEMO_PASSWORD"):
                call_command("seed_demo_data", stdout=StringIO())
        collision = User.objects.create_user(username="secretary_demo", role=User.Role.PATIENT)
        with self.assertRaisesMessage(CommandError, "does not match the demo role"):
            self.seed()
        self.assertEqual(User.objects.get().pk, collision.pk)
        self.assertFalse(Patient.objects.exists())
