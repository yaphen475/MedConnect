from datetime import time

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.agenda.models import Appointment
from apps.dossiers.models import MedicalReport, Prescription
from apps.patients.models import Patient

User = get_user_model()

SECRET_MEDICAL = "Antecedents cardiologiques secrets"


class PatientPermissionTests(TestCase):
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
            user=cls.patient_a,
            first_name="Alice",
            last_name="Armand",
            phone="0600000001",
            medical_notes=SECRET_MEDICAL,
            administrative_notes="Dossier administratif A",
        )
        cls.file_b = Patient.objects.create(
            user=cls.patient_b,
            first_name="Bruno",
            last_name="Bernard",
            medical_notes="B antecedent",
        )

    def test_login_required_on_list(self):
        response = self.client.get(reverse("patients:list"))
        self.assertRedirects(
            response,
            f'{reverse("accounts:login")}?next={reverse("patients:list")}',
        )

    def test_doctor_sees_medical_data(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("patients:list"))
        self.assertContains(response, "Alice")
        response = self.client.get(
            reverse("patients:detail", args=[self.file_a.pk])
        )
        self.assertContains(response, SECRET_MEDICAL)

    def test_secretary_list_and_detail_hide_medical_data(self):
        """US-04 / RG-07: the secretary never sees medical fields."""
        self.client.force_login(self.secretary)
        response = self.client.get(reverse("patients:list"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, SECRET_MEDICAL)

    def test_patient_list_loads_linked_accounts_with_bounded_queries(self):
        self.client.force_login(self.secretary)
        Patient.objects.filter(pk=self.file_a.pk).update(first_name="", last_name="")
        url = reverse("patients:list")
        with self.assertNumQueries(3):
            small = self.client.get(url, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(small, "Patient files")
        self.assertContains(small, '<td class="fw-semibold">pat_a</td>', html=True)

        for index in range(7):
            account = User.objects.create_user(username=f"unnamed-{index}", role=User.Role.PATIENT)
            Patient.objects.create(user=account, medical_notes=f"Private medical note {index}")
        with self.assertNumQueries(3):
            large = self.client.get(url, HTTP_ACCEPT_LANGUAGE="fr")
        self.assertContains(large, "Fiches des patients")
        self.assertContains(large, '<td class="fw-semibold">unnamed-6</td>', html=True)
        self.assertEqual(list(large.context["patients"])[-1], self.file_b)
        self.assertNotContains(large, SECRET_MEDICAL)
        self.assertNotContains(large, "Private medical note")

        response = self.client.get(
            reverse("patients:detail", args=[self.file_a.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Restricted area")
        self.assertNotContains(response, SECRET_MEDICAL)

    def test_admin_has_no_access_to_patient_data(self):
        """RG-12: the technical administrator has no medical/data access."""
        self.client.force_login(self.admin)
        for url in (
            reverse("patients:list"),
            reverse("patients:detail", args=[self.file_a.pk]),
            reverse("patients:create"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 403)

    def test_patient_only_reads_his_own_file(self):
        """RG-06."""
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("patients:list"), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice")

        response = self.client.get(
            reverse("patients:detail", args=[self.file_a.pk])
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.get(
            reverse("patients:detail", args=[self.file_b.pk])
        )
        self.assertEqual(response.status_code, 403)

    def test_secretary_cannot_write_medical_notes(self):
        """US-04: medical fields cannot be forged by a non-doctor."""
        self.client.force_login(self.secretary)
        url = reverse("patients:edit", args=[self.file_a.pk])
        response = self.client.post(
            url,
            {
                "first_name": "Alice",
                "last_name": "Armand",
                "birth_date": "",
                "phone": "0611111111",
                "email": "",
                "address": "1 rue de la Paix",
                "social_security_number": "",
                "administrative_notes": "updated by secretary",
                "medical_notes": "HACKED BY SECRETARY",
                "user": self.patient_a.pk,
            },
        )
        self.file_a.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.file_a.medical_notes, SECRET_MEDICAL)
        self.assertEqual(self.file_a.phone, "0611111111")

    def test_doctor_can_update_medical_notes(self):
        self.client.force_login(self.doctor)
        url = reverse("patients:edit", args=[self.file_a.pk])
        self.client.post(
            url,
            {
                "first_name": "Alice",
                "last_name": "Armand",
                "birth_date": "1980-04-12",
                "phone": "0622222222",
                "email": "alice@example.com",
                "address": "2 rue des Lilas",
                "social_security_number": "1 80 04 75 111 111 42",
                "administrative_notes": "updated by doctor",
                "medical_notes": "Nouvelles observations",
                "user": self.patient_a.pk,
            },
        )
        self.file_a.refresh_from_db()
        self.assertEqual(self.file_a.medical_notes, "Nouvelles observations")
        self.assertEqual(self.file_a.birth_date.isoformat(), "1980-04-12")

    def test_secretary_can_create_a_patient_file(self):
        self.client.force_login(self.secretary)
        response = self.client.post(
            reverse("patients:create"),
            {
                "first_name": "Charlie",
                "last_name": "Chevalier",
                "birth_date": "1991-01-01",
                "phone": "0633333333",
                "email": "charlie@example.com",
                "address": "",
                "social_security_number": "",
                "administrative_notes": "",
                "medical_notes": "should be ignored",
            },
        )
        self.assertEqual(response.status_code, 302)
        created = Patient.objects.get(last_name="Chevalier")
        self.assertEqual(created.medical_notes, "")

    def test_patient_cannot_create_a_file(self):
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("patients:create"))
        self.assertEqual(response.status_code, 403)

    def test_edit_form_omits_account_in_both_languages(self):
        url = reverse("patients:edit", args=[self.file_a.pk])
        for editor in (self.doctor, self.secretary):
            self.client.force_login(editor)
            for language in ("en", "fr"):
                with self.subTest(role=editor.role, language=language):
                    response = self.client.get(url, HTTP_ACCEPT_LANGUAGE=language)
                    self.assertContains(response, 'name="first_name"')
                    self.assertEqual(response["Content-Language"], language)
                    self.assertNotContains(response, 'name="user"')

    def test_edit_cannot_reassign_or_remove_account_access(self):
        other_account = User.objects.create_user(
            username="unassigned", role=User.Role.PATIENT
        )
        day = timezone.localdate()
        report = MedicalReport.objects.create(
            patient=self.file_a,
            consultation_date=day,
            title="Ownership test report",
            author=self.doctor,
        )
        prescription = Prescription.objects.create(
            patient=self.file_a,
            issued_date=day,
            title="Ownership test prescription",
            author=self.doctor,
        )
        appointment = Appointment.objects.create(
            patient=self.file_a,
            date=day,
            start_time=time(10),
            status=Appointment.Status.CONFIRMED,
            motif="Ownership test appointment",
        )
        edit_url = reverse("patients:edit", args=[self.file_a.pk])
        detail_url = reverse("patients:detail", args=[self.file_a.pk])
        protected_pages = (
            (reverse("dossiers:reports"), report.title),
            (reverse("dossiers:prescriptions"), prescription.title),
            (reverse("agenda:my"), appointment.motif),
        )

        account_payloads = ({"user": other_account.pk}, {"user": ""}, {})
        for editor in (self.doctor, self.secretary):
            for index, account_payload in enumerate(account_payloads):
                with self.subTest(role=editor.role, account=account_payload):
                    self.client.force_login(editor)
                    phone = f"06000000{editor.pk}{index}"
                    response = self.client.post(
                        edit_url,
                        {
                            "first_name": self.file_a.first_name,
                            "last_name": self.file_a.last_name,
                            "phone": phone,
                            "medical_notes": SECRET_MEDICAL,
                            **account_payload,
                        },
                    )
                    self.assertRedirects(response, detail_url)
                    self.file_a.refresh_from_db()
                    self.assertEqual(self.file_a.user_id, self.patient_a.pk)
                    self.assertEqual(self.file_a.phone, phone)

                    self.client.force_login(other_account)
                    self.assertEqual(
                        self.client.get(detail_url).status_code, 403
                    )
                    for url, text in protected_pages:
                        self.assertNotContains(self.client.get(url), text)

                    self.client.force_login(self.patient_a)
                    self.assertContains(self.client.get(detail_url), "Alice")
                    for url, text in protected_pages:
                        self.assertContains(self.client.get(url), text)

    def test_edit_cannot_link_an_existing_unlinked_file(self):
        patient = Patient.objects.create(first_name="Charlie", last_name="Chevalier")
        account = User.objects.create_user(
            username="unassigned", role=User.Role.PATIENT
        )
        for editor in (self.doctor, self.secretary):
            with self.subTest(role=editor.role):
                self.client.force_login(editor)
                response = self.client.post(
                    reverse("patients:edit", args=[patient.pk]),
                    {
                        "first_name": patient.first_name,
                        "last_name": patient.last_name,
                        "user": account.pk,
                    },
                )
                self.assertRedirects(
                    response, reverse("patients:detail", args=[patient.pk])
                )
                patient.refresh_from_db()
                self.assertIsNone(patient.user_id)

    def test_create_can_link_only_an_unassigned_patient_account(self):
        url = reverse("patients:create")
        for editor in (self.doctor, self.secretary):
            with self.subTest(role=editor.role):
                self.client.force_login(editor)
                account = User.objects.create_user(
                    username=f"{editor.username}_new_patient", role=User.Role.PATIENT
                )
                fields = {
                    "first_name": "Charlie",
                    "last_name": "Chevalier",
                }
                for unavailable in (self.patient_a, self.admin):
                    response = self.client.post(
                        url, {**fields, "user": unavailable.pk}
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("user", response.context["form"].errors)

                response = self.client.post(url, {**fields, "user": account.pk})
                patient = Patient.objects.get(user=account)
                self.assertRedirects(
                    response, reverse("patients:detail", args=[patient.pk])
                )

    def test_secretary_never_sees_nor_writes_the_ssn(self):
        """RG-08: data not needed at the reception desk are masked."""
        SSN = "1 80 04 75 111 111 42"
        self.file_a.social_security_number = SSN
        self.file_a.save(update_fields=["social_security_number"])

        self.client.force_login(self.secretary)

        # Masked on the detail page.
        response = self.client.get(
            reverse("patients:detail", args=[self.file_a.pk])
        )
        self.assertNotContains(response, SSN)
        self.assertContains(response, "Restricted")

        # Absent from the edit form.
        response = self.client.get(
            reverse("patients:edit", args=[self.file_a.pk])
        )
        self.assertNotContains(response, SSN)
        self.assertNotContains(response, "social_security_number")

        # A posted value is ignored (field removed for the secretary).
        self.client.post(
            reverse("patients:edit", args=[self.file_a.pk]),
            {
                "first_name": "Alice",
                "last_name": "Armand",
                "birth_date": "",
                "phone": "0600000001",
                "email": "",
                "address": "",
                "social_security_number": "FORGED-BY-SECRETARY",
                "administrative_notes": "",
                "user": self.patient_a.pk,
            },
        )
        self.file_a.refresh_from_db()
        self.assertEqual(self.file_a.social_security_number, SSN)

    def test_doctor_sees_the_ssn(self):
        SSN = "1 80 04 75 111 111 42"
        self.file_a.social_security_number = SSN
        self.file_a.save(update_fields=["social_security_number"])

        self.client.force_login(self.doctor)
        response = self.client.get(
            reverse("patients:detail", args=[self.file_a.pk])
        )
        self.assertContains(response, SSN)

    def test_patient_reads_his_own_ssn(self):
        SSN = "1 80 04 75 111 111 42"
        self.file_a.social_security_number = SSN
        self.file_a.save(update_fields=["social_security_number"])

        self.client.force_login(self.patient_a)
        response = self.client.get(
            reverse("patients:detail", args=[self.file_a.pk])
        )
        self.assertContains(response, SSN)
