from datetime import date

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.dossiers.models import MedicalReport, Prescription, PrescriptionItem
from apps.patients.models import Patient

User = get_user_model()

DAY = date(2026, 11, 10)


class DossiersPermissionTests(TestCase):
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
        cls.report_a = MedicalReport.objects.create(
            patient=cls.file_a,
            consultation_date=DAY,
            title="Bilan annuel Alice",
            content="Contenu medical ultra prive Alice",
            author=cls.doctor,
        )
        cls.report_b = MedicalReport.objects.create(
            patient=cls.file_b,
            consultation_date=DAY,
            title="Bilan annuel Bruno",
            content="Contenu medical ultra prive Bruno",
            author=cls.doctor,
        )
        cls.prescription_a = Prescription.objects.create(
            patient=cls.file_a,
            issued_date=DAY,
            author=cls.doctor,
        )
        PrescriptionItem.objects.create(
            prescription=cls.prescription_a,
            medication="Paracetamol 500mg",
            dosage="1 comprime",
            instructions="matin et soir",
        )
        cls.prescription_b = Prescription.objects.create(
            patient=cls.file_b,
            issued_date=DAY,
            author=cls.doctor,
        )
        PrescriptionItem.objects.create(
            prescription=cls.prescription_b,
            medication="Medicament prive Bruno",
        )

    # --- US-11 / US-12 -----------------------------------------------------

    def test_doctor_reads_all_reports(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("dossiers:reports"))
        self.assertContains(response, "Bilan annuel Alice")
        self.assertContains(response, "Bilan annuel Bruno")

    def test_doctor_reads_patient_history_chronologically(self):
        MedicalReport.objects.create(
            patient=self.file_a,
            consultation_date=date(2025, 1, 5),
            title="Ancien bilan",
            content="plus ancien",
            author=self.doctor,
        )
        self.client.force_login(self.doctor)
        response = self.client.get(
            reverse("dossiers:patient_history", args=[self.file_a.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ancien bilan")
        self.assertContains(response, "Bilan annuel Alice")
        content = response.content.decode()
        self.assertLess(
            content.index("Ancien bilan"),
            content.index("Bilan annuel Alice"),
        )

    def test_secretary_has_no_access_to_records(self):
        """US-11 / RG-07: no medical record for the secretary."""
        self.client.force_login(self.secretary)
        for url in (
            reverse("dossiers:reports"),
            reverse("dossiers:report_new"),
            reverse("dossiers:patient_history", args=[self.file_a.pk]),
            reverse("dossiers:prescriptions"),
            reverse("dossiers:prescription_new"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 403)

    def test_admin_has_no_access_to_records(self):
        """RG-12."""
        self.client.force_login(self.admin)
        for url in (
            reverse("dossiers:reports"),
            reverse("dossiers:prescriptions"),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_patient_only_sees_his_own_reports(self):
        """US-12 / RG-06."""
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("dossiers:reports"))
        self.assertContains(response, "Bilan annuel Alice")
        self.assertNotContains(response, "Bilan annuel Bruno")

    def test_patient_cannot_open_another_patient_history(self):
        self.client.force_login(self.patient_a)
        response = self.client.get(
            reverse("dossiers:patient_history", args=[self.file_a.pk])
        )
        self.assertEqual(response.status_code, 403)

    def test_doctor_creates_a_report_for_the_right_patient(self):
        self.client.force_login(self.doctor)
        response = self.client.post(
            reverse("dossiers:report_new"),
            {
                "patient": self.file_b.pk,
                "consultation_date": "2026-11-12",
                "title": "Consultation suivie",
                "content": "Nouveau contenu",
            },
        )
        report = MedicalReport.objects.get(title="Consultation suivie")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(report.patient, self.file_b)
        self.assertEqual(report.author, self.doctor)
        self.assertEqual(report.consultation_date, date(2026, 11, 12))

    def test_patient_cannot_create_a_report(self):
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("dossiers:report_new"))
        self.assertEqual(response.status_code, 403)

    def test_doctor_can_void_report_without_changing_original_record(self):
        voider = User.objects.create_user(username="other_doctor", role=User.Role.DOCTOR)
        report = self.report_a
        url = reverse("dossiers:report_void", args=[report.pk])
        history = reverse("dossiers:patient_history", args=[report.patient_id])
        original = (
            report.content,
            report.title,
            report.author_id,
            report.patient_id,
            report.created_at,
            report.consultation_date,
        )
        self.client.force_login(voider)
        before = timezone.now()
        response = self.client.post(
            url,
            {
                "reason": "  Rapport en double  ",
                "content": "Replacement",
                "author": voider.pk,
                "patient": self.file_b.pk,
                "voided_by": self.admin.pk,
            },
            follow=True,
            HTTP_ACCEPT_LANGUAGE="fr",
        )

        self.assertRedirects(response, history)
        self.assertContains(response, "Compte rendu médical invalidé.")
        self.assertContains(response, "Invalidé par other_doctor")
        self.assertContains(response, "Rapport en double")
        self.assertContains(response, report.content)
        self.assertNotContains(response, url)
        self.assertEqual(MedicalReport.objects.count(), 2)
        report.refresh_from_db()
        self.assertEqual(
            (
                report.content,
                report.title,
                report.author_id,
                report.patient_id,
                report.created_at,
                report.consultation_date,
            ),
            original,
        )
        self.assertEqual(report.voided_by, voider)
        self.assertEqual(report.void_reason, "Rapport en double")
        self.assertLessEqual(before, report.voided_at)
        self.assertLessEqual(report.voided_at, timezone.now())

    def test_patient_only_sees_active_own_reports_after_voiding(self):
        active = MedicalReport.objects.create(
            patient=self.file_a,
            consultation_date=DAY,
            title="Active report for Alice",
            content="Active report content",
            author=self.doctor,
        )
        self.client.force_login(self.doctor)
        self.client.post(
            reverse("dossiers:report_void", args=[self.report_a.pk]),
            {"reason": "Private void reason"},
        )
        reports = reverse("dossiers:reports")
        response = self.client.get(reports)
        self.assertContains(response, "Voided")
        self.assertContains(response, self.report_a.content)

        self.client.force_login(self.patient_a)
        response = self.client.get(reports)
        self.assertContains(response, active.title)
        self.assertNotContains(response, self.report_b.title)
        self.assertNotContains(response, self.report_a.title)
        self.assertNotContains(response, self.report_a.content)
        self.assertNotContains(response, "Private void reason")
        history = reverse("dossiers:patient_history", args=[self.file_a.pk])
        self.assertEqual(self.client.get(history).status_code, 403)
        for user in (self.secretary, self.admin):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                for url in (reports, history):
                    self.assertNotContains(
                        self.client.get(url), self.report_a.content, status_code=403
                    )

    def test_nondoctors_cannot_void_reports(self):
        url = reverse("dossiers:report_void", args=[self.report_a.pk])
        for user in (self.patient_a, self.patient_b, self.secretary, self.admin):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.post(url, {"reason": "Unauthorized attempt"})
                self.assertEqual(response.status_code, 403)
        self.report_a.refresh_from_db()
        self.assertIsNone(self.report_a.voided_at)

    def test_void_reason_is_required_and_limited(self):
        self.client.force_login(self.doctor)
        url = reverse("dossiers:report_void", args=[self.report_a.pk])
        for data, error in (
            ({}, "This field is required."),
            ({"reason": "   "}, "This field is required."),
            ({"reason": "x" * 501}, "at most 500 characters"),
        ):
            with self.subTest(data=data):
                response = self.client.post(url, data, follow=True)
                self.assertContains(response, error)
                self.report_a.refresh_from_db()
                self.assertIsNone(self.report_a.voided_at)
                self.assertIsNone(self.report_a.voided_by_id)
                self.assertEqual(self.report_a.void_reason, "")

    def test_second_void_attempt_preserves_first_void_details(self):
        self.client.force_login(self.doctor)
        report = self.report_a
        url = reverse("dossiers:report_void", args=[report.pk])
        self.client.post(url, {"reason": "Original reason"})
        report.refresh_from_db()
        original_voided_at = report.voided_at
        second_doctor = User.objects.create_user(
            username="second_doctor", role=User.Role.DOCTOR
        )
        self.client.force_login(second_doctor)

        response = self.client.post(url, {"reason": "Second reason"}, follow=True)
        self.assertContains(response, "This report has already been voided.")
        report.refresh_from_db()
        self.assertEqual(report.voided_by, self.doctor)
        self.assertEqual(report.voided_at, original_voided_at)
        self.assertEqual(report.void_reason, "Original reason")

    def test_void_requires_post_and_csrf_and_legacy_delete_is_unavailable(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.doctor)
        report = self.report_a
        url = reverse("dossiers:report_void", args=[report.pk])
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(url, {"reason": "Missing token"}).status_code, 403)
        self.client.force_login(self.doctor)
        self.assertEqual(
            self.client.post(f"/dossiers/reports/{report.pk}/delete/").status_code, 404
        )
        report.refresh_from_db()
        self.assertIsNone(report.voided_at)

    def test_doctor_can_follow_history_link_for_unlinked_patient_file(self):
        patient = Patient.objects.create(first_name="Unlinked", last_name="Patient")
        report = MedicalReport.objects.create(
            patient=patient,
            consultation_date=DAY,
            title="Report for unlinked patient",
            content="Synthetic consultation",
            author=self.doctor,
        )
        detail = reverse("patients:detail", args=[patient.pk])
        history = reverse("dossiers:patient_history", args=[patient.pk])
        self.client.force_login(self.doctor)
        self.assertContains(self.client.get(detail), f'href="{history}"')
        self.assertContains(self.client.get(history), report.title)
        self.client.force_login(self.secretary)
        self.assertNotContains(self.client.get(detail), f'href="{history}"')
        self.assertEqual(self.client.get(history).status_code, 403)

    # --- US-13 / US-14 -----------------------------------------------------

    def test_patient_only_sees_his_own_prescriptions(self):
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("dossiers:prescriptions"))
        self.assertContains(response, "Paracetamol 500mg")
        self.assertNotContains(response, "Medicament prive Bruno")

    def test_patient_cannot_create_a_prescription(self):
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("dossiers:prescription_new"))
        self.assertEqual(response.status_code, 403)

    def test_doctor_creates_prescription_with_lines(self):
        self.client.force_login(self.doctor)
        response = self.client.post(
            reverse("dossiers:prescription_new"),
            {
                "patient": self.file_a.pk,
                "issued_date": "2026-11-13",
                "title": "Ordonnance test",
                "notes": "demo",
                "items-TOTAL_FORMS": "3",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-medication": "Ibuprofene 400mg",
                "items-0-dosage": "1 cp",
                "items-0-instructions": "après le repas",
                "items-1-medication": "",
                "items-1-dosage": "",
                "items-1-instructions": "",
                "items-2-medication": "",
                "items-2-dosage": "",
                "items-2-instructions": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        prescription = Prescription.objects.get(title="Ordonnance test")
        self.assertEqual(prescription.patient, self.file_a)
        self.assertEqual(prescription.items.count(), 1)

    def test_empty_prescription_is_rejected(self):
        self.client.force_login(self.doctor)
        response = self.client.post(
            reverse("dossiers:prescription_new"),
            {
                "patient": self.file_a.pk,
                "issued_date": "2026-11-13",
                "title": "Vide",
                "notes": "",
                "items-TOTAL_FORMS": "3",
                "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-medication": "",
                "items-0-dosage": "",
                "items-0-instructions": "",
                "items-1-medication": "",
                "items-1-dosage": "",
                "items-1-instructions": "",
                "items-2-medication": "",
                "items-2-dosage": "",
                "items-2-instructions": "",
            },
            follow=True,
        )
        self.assertContains(response, "Add at least one medication line")
        self.assertFalse(Prescription.objects.filter(title="Vide").exists())
