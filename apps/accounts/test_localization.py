import json
from datetime import date, datetime, time, timezone
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils.translation import override

from apps.accounts.models import User
from apps.agenda.models import Appointment
from apps.messaging.models import Conversation, Message
from apps.patients.models import Patient


class LocalizationTests(TestCase):
    day = date(2026, 7, 13)

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user(username="doctor", role=User.Role.DOCTOR)
        cls.secretary = User.objects.create_user(username="secretary", role=User.Role.SECRETARY)
        cls.patient = User.objects.create_user(username="patient", role=User.Role.PATIENT)
        cls.file = Patient.objects.create(user=cls.patient, first_name="Camille", last_name="Martin")
        Appointment.objects.create(
            patient=cls.file, date=cls.day, start_time=time(13, 30),
            status=Appointment.Status.CONFIRMED,
        )

    def test_schedule_pluralization_and_localized_dates(self):
        self.client.force_login(self.secretary)
        url = reverse("agenda:view")
        cases = (
            ("en", "Schedule for Monday, July 13, 2026", "1:30 p.m.",
             "1 appointment slot available.", "2 appointment slots available."),
            ("fr", "Planning du lundi 13 juillet 2026", "13:30",
             "1 créneau disponible.", "2 créneaux disponibles."),
        )
        for language, heading, clock, singular, plural in cases:
            self.client.cookies["django_language"] = language
            for count, label in ((1, singular), (2, plural)):
                with self.subTest(language=language, count=count), patch(
                    "apps.agenda.views.services.available_slots",
                    return_value=[time(9)] * count,
                ):
                    response = self.client.get(url, {"date": self.day.isoformat()})
                    self.assertContains(response, heading)
                    self.assertContains(response, clock)
                    self.assertContains(response, label)

    def test_dashboard_formats_appointment_and_keeps_iso_time_attribute(self):
        self.client.force_login(self.doctor)
        cases = (
            ("en", "July 13, 2026 · 1:30 p.m."),
            ("fr", "13 juillet 2026 · 13:30"),
        )
        now = datetime(2026, 7, 13, 11, 0, tzinfo=timezone.utc)
        for language, label in cases:
            self.client.cookies["django_language"] = language
            with self.subTest(language=language), patch(
                "apps.accounts.dashboard.timezone.now", return_value=now
            ):
                response = self.client.get(reverse("accounts:dashboard"))
                self.assertContains(response, f'<time datetime="2026-07-13T13:30:00">{label}</time>')

    def test_booking_keeps_machine_values_and_localizes_status_and_confirmation(self):
        self.client.force_login(self.patient)
        now = datetime(2026, 7, 13, 7, 0, tzinfo=timezone.utc)
        cases = (
            ("en", "Your request stays pending", "July 13, 2026 at 10 a.m.", "10:00"),
            ("fr", "Votre demande reste en attente", "13 juillet 2026 à 10:30", "10:30"),
        )
        with patch("apps.agenda.services.timezone.now", return_value=now):
            for language, status, date_label, slot in cases:
                with self.subTest(language=language):
                    self.client.cookies["django_language"] = language
                    response = self.client.get(reverse("agenda:slots"), {"date": self.day.isoformat()})
                    self.assertContains(response, status)
                    self.assertContains(response, f'name="start_time" value="{slot}"')
                    self.assertContains(response, f'name="date" value="{self.day.isoformat()}"')
                    response = self.client.post(
                        reverse("agenda:slot_request"),
                        {"date": self.day.isoformat(), "start_time": slot},
                        follow=True,
                    )
                    self.assertContains(response, date_label)

    def test_forms_use_localized_labels_defaults_and_required_errors(self):
        self.client.force_login(self.doctor)
        cases = (
            ("en", "First name", "Recipient", "Demonstration prescription", "This field is required."),
            ("fr", "Prénom", "Destinataire", "Ordonnance de démonstration", "Ce champ est obligatoire."),
        )
        for language, name, recipient, prescription, required in cases:
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                patient_form = self.client.post(reverse("patients:create"), {})
                self.assertContains(patient_form, name)
                self.assertFormError(patient_form.context["form"], "first_name", required)
                compose = self.client.post(reverse("messaging:compose"), {})
                self.assertContains(compose, recipient)
                self.assertFormError(compose.context["form"], "recipient", required)
                response = self.client.get(reverse("dossiers:prescription_new"))
                self.assertContains(response, f'value="{prescription}"')

    def test_live_and_rendered_message_timestamps_match_in_paris_time(self):
        self.client.force_login(self.patient)
        conversation, _ = Conversation.direct(self.doctor, self.patient)
        message = Message.objects.create(conversation=conversation, sender=self.doctor, body="Test")
        before_midnight_utc = datetime(2026, 7, 12, 22, 30, tzinfo=timezone.utc)
        Message.objects.filter(pk=message.pk).update(sent_at=before_midnight_utc)
        for language, timestamp in (("en", "07/13/2026 12:30 a.m."), ("fr", "13/07/2026 00:30")):
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                page = self.client.get(reverse("messaging:thread", args=[conversation.pk]))
                self.assertContains(page, timestamp)
                stream = self.client.get(reverse("messaging:thread_events", args=[conversation.pk]))
                try:
                    with override("en" if language == "fr" else "fr"):
                        events = iter(stream.streaming_content)
                        next(events)
                        payload = next(events).decode().split("data: ", 1)[1]
                finally:
                    stream.close()
                self.assertEqual(json.loads(payload)["sent_at"], timestamp)

    @override_settings(DEBUG=False)
    def test_error_pages_preserve_status_and_use_the_request_language(self):
        self.client.force_login(self.patient)
        csrf_client = Client(enforce_csrf_checks=True)
        cases = (
            ("en", "Access restricted", "Page not found", "Form submission blocked"),
            ("fr", "Accès restreint", "Page introuvable", "Envoi du formulaire bloqué"),
        )
        for language, forbidden, missing, csrf in cases:
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                csrf_client.cookies["django_language"] = language
                self.assertContains(self.client.get(reverse("accounts:users")), forbidden, status_code=403)
                self.assertContains(self.client.get("/nonexistent/"), missing, status_code=404)
                response = csrf_client.post(reverse("accounts:login"), {})
                self.assertContains(response, csrf, status_code=403)

    @override_settings(CHATBOT_RAG_ENABLED=False)
    def test_document_based_chat_label_and_source_use_the_active_language(self):
        self.client.force_login(self.patient)
        cases = (
            ("en", "What are the opening hours?", "Document-based answer", "Practice opening hours"),
            ("fr", "Quels sont les horaires ?", "Réponse documentaire", "Horaires du cabinet"),
        )
        for language, question, label, title in cases:
            with self.subTest(language=language):
                self.client.cookies["django_language"] = language
                response = self.client.post(reverse("chatbot:chat"), {"question": question})
                self.assertContains(response, label)
                entry = response.context["history"][-1]
                self.assertEqual(entry["sources"], [title])
                self.assertEqual(entry["source_ids"], ["horaires"])
