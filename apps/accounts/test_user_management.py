from datetime import time

from django.contrib.auth.hashers import identify_hasher
from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.services import admin_account_write
from apps.agenda.models import Appointment
from apps.agenda.services import request_appointment
from apps.dossiers.models import MedicalReport, Prescription
from apps.messaging.models import Conversation, Message
from apps.patients.models import Patient


class UserManagementTests(TestCase):
    password = "Strong-Account-Pass!42"

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username="technical_admin", role=User.Role.ADMIN)
        cls.doctor = User.objects.create_user(
            username="clinic_doctor", role=User.Role.DOCTOR, password=cls.password
        )
        cls.secretary = User.objects.create_user(username="clinic_secretary", role=User.Role.SECRETARY)
        cls.patient = User.objects.create_user(username="clinic_patient", role=User.Role.PATIENT)
        cls.patient_file = Patient.objects.create(user=cls.patient, medical_notes="Private note")
        cls.users_url = reverse("accounts:users")
        cls.create_url = reverse("accounts:user_create")

    def setUp(self):
        self.client.force_login(self.admin)

    def account_url(self, action, account):
        return reverse(f"accounts:user_{action}", args=[account.pk])

    def creation_data(self, username="new_account", role=User.Role.PATIENT):
        return {
            "username": username,
            "role": role,
            "password1": self.password,
            "password2": self.password,
        }

    def test_create_all_roles_with_hashed_password_and_no_permissions(self):
        fields = self.client.get(self.create_url).context["form"].fields
        self.assertEqual(set(fields), {"username", "role", "password1", "password2"})
        forged = {"is_staff": "on", "is_superuser": "on", "groups": [1], "user_permissions": [1]}
        for role in User.Role.values:
            with self.subTest(role=role):
                username = f"new_{role.lower()}"
                response = self.client.post(self.create_url, self.creation_data(username, role) | forged)
                self.assertRedirects(response, self.users_url)
                account = User.objects.get(username=username)
                self.assertEqual(account.role, role)
                self.assertTrue(account.is_active)
                self.assertTrue(account.check_password(self.password))
                self.assertNotEqual(account.password, self.password)
                self.assertEqual(identify_hasher(account.password).algorithm, "pbkdf2_sha256")
                self.assertFalse(account.is_staff)
                self.assertFalse(account.is_superuser)
                self.assertFalse(account.groups.exists())
                self.assertFalse(account.user_permissions.exists())

    def test_create_validates_usernames_roles_and_passwords(self):
        baseline = User.objects.count()
        cases = (
            ({"username": "CLINIC_DOCTOR"}, "username"),
            ({"username": "has spaces"}, "username"),
            ({"role": "SUPERUSER"}, "role"),
            ({"password2": "does not match"}, "password2"),
            ({"password1": "password", "password2": "password"}, "password2"),
            ({"password1": "", "password2": ""}, "password1"),
        )
        for overrides, field in cases:
            with self.subTest(field=field, values=overrides):
                response = self.client.post(self.create_url, self.creation_data() | overrides)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.assertEqual(User.objects.count(), baseline)

    def test_edit_changes_username_and_safe_role_only(self):
        url = self.account_url("edit", self.doctor)
        self.assertEqual(set(self.client.get(url).context["form"].fields), {"username", "role"})
        old_password = self.doctor.password
        response = self.client.post(
            url,
            {
                "username": "renamed_doctor",
                "role": User.Role.SECRETARY,
                "password1": "replacement-password",
                "password2": "replacement-password",
                "is_active": "false",
                "is_staff": "on",
                "is_superuser": "on",
            },
        )
        self.assertRedirects(response, self.users_url)
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.username, "renamed_doctor")
        self.assertEqual(self.doctor.role, User.Role.SECRETARY)
        self.assertTrue(self.doctor.is_active)
        self.assertFalse(self.doctor.is_staff)
        self.assertFalse(self.doctor.is_superuser)
        self.assertEqual(self.doctor.password, old_password)
        self.assertEqual(self.doctor.session_version, 1)

    def test_edit_rejects_case_insensitive_duplicate_username(self):
        response = self.client.post(
            self.account_url("edit", self.doctor),
            {"username": self.patient.username.upper(), "role": self.doctor.role},
        )
        self.assertIn("username", response.context["form"].errors)
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.username, "clinic_doctor")

    def test_list_displays_roles_status_and_activation_actions(self):
        deactivate = self.account_url("deactivate", self.doctor)
        response = self.client.get(self.users_url)
        self.assertContains(response, self.doctor.username)
        self.assertContains(response, "Doctor")
        self.assertContains(response, ">Active</span>")
        self.assertContains(response, deactivate)
        response = self.client.post(deactivate, {"is_active": "true"}, follow=True)
        self.assertContains(response, "User account deactivated.")
        self.assertContains(response, ">Inactive</span>")
        self.assertNotContains(response, deactivate)
        self.doctor.refresh_from_db()
        self.assertFalse(self.doctor.is_active)
        activate = self.account_url("activate", self.doctor)
        self.assertContains(response, activate)
        response = self.client.post(activate, {"is_active": "false"}, follow=True)
        self.assertContains(response, "User account activated.")
        self.doctor.refresh_from_db()
        self.assertTrue(self.doctor.is_active)

    def test_only_admins_can_open_or_post_to_user_management(self):
        paths = (
            self.users_url,
            self.create_url,
            self.account_url("edit", self.admin),
            self.account_url("activate", self.admin),
            self.account_url("deactivate", self.admin),
        )
        staff_user = User.objects.create_superuser(
            username="clinical_superuser", role=User.Role.DOCTOR, password=self.password
        )
        for account in (self.doctor, self.secretary, self.patient, staff_user):
            self.client.force_login(account)
            for path in paths:
                with self.subTest(role=account.role, path=path):
                    self.assertEqual(self.client.get(path).status_code, 403)
                    forged = self.creation_data("forged_admin", User.Role.ADMIN)
                    self.assertEqual(self.client.post(path, forged).status_code, 403)
        self.assertFalse(User.objects.filter(username="forged_admin").exists())
        self.assertTrue(User.objects.get(pk=self.admin.pk).is_active)
        self.assertEqual(Client().get(self.users_url).status_code, 302)

    def test_status_changes_require_post_and_csrf(self):
        url = self.account_url("deactivate", self.doctor)
        self.assertEqual(self.client.get(url).status_code, 405)
        protected_client = Client(enforce_csrf_checks=True)
        protected_client.force_login(self.admin)
        self.assertEqual(protected_client.post(url).status_code, 403)
        self.assertEqual(protected_client.post(self.create_url, self.creation_data()).status_code, 403)
        self.assertTrue(User.objects.get(pk=self.doctor.pk).is_active)

    def test_current_admin_cannot_deactivate_or_demote_self(self):
        User.objects.create_user(username="backup_admin", role=User.Role.ADMIN)
        response = self.client.post(self.account_url("deactivate", self.admin), follow=True)
        message = "You cannot deactivate or demote your own administrator account."
        self.assertContains(response, message)
        response = self.client.post(
            self.account_url("edit", self.admin),
            {"username": self.admin.username, "role": User.Role.DOCTOR},
        )
        self.assertFormError(response.context["form"], "role", message)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, User.Role.ADMIN)

    def test_last_active_admin_remains_when_other_admin_is_inactive(self):
        User.objects.create_user(username="inactive_admin", role=User.Role.ADMIN, is_active=False)
        message = "The last active administrator must retain access."
        response = self.client.post(self.account_url("deactivate", self.admin), follow=True)
        self.assertContains(response, message)
        response = self.client.post(
            self.account_url("edit", self.admin),
            {"username": self.admin.username, "role": User.Role.PATIENT},
        )
        self.assertFormError(response.context["form"], "role", message)
        self.assertEqual(User.objects.filter(role=User.Role.ADMIN, is_active=True).count(), 1)

    def test_stale_admin_cannot_write_after_deactivation_and_reactivation(self):
        other_admin = User.objects.create_user(username="second_admin", role=User.Role.ADMIN)
        for action in ("deactivate", "activate"):
            self.assertRedirects(
                self.client.post(self.account_url(action, other_admin)), self.users_url
            )
            with self.assertRaises(PermissionDenied):
                with admin_account_write(other_admin):
                    self.fail("A revoked administrator reached a write transaction")

    def test_each_protected_relationship_blocks_role_changes(self):
        date = timezone.localdate()
        conversation = Conversation.objects.create()
        conversation.participants.add(self.secretary)
        links = {
            "profile": lambda user: Patient.objects.create(user=user),
            "requested": lambda user: Appointment.objects.create(
                patient=self.patient_file, requested_by=user, date=date, start_time=time(10)
            ),
            "processed": lambda user: Appointment.objects.create(
                patient=self.patient_file, processed_by=user, date=date, start_time=time(11)
            ),
            "report": lambda user: MedicalReport.objects.create(
                patient=self.patient_file, author=user, consultation_date=date
            ),
            "voided": lambda user: MedicalReport.objects.create(
                patient=self.patient_file, voided_by=user, consultation_date=date
            ),
            "prescription": lambda user: Prescription.objects.create(
                patient=self.patient_file, author=user, issued_date=date
            ),
            "conversation": lambda user: conversation.participants.add(user),
            "message": lambda user: Message.objects.create(
                conversation=conversation, sender=user, body="Private message"
            ),
        }
        for link_name, link in links.items():
            with self.subTest(link=link_name):
                role = User.Role.PATIENT if link_name in {"profile", "requested"} else User.Role.DOCTOR
                account = User.objects.create_user(username=f"linked_{link_name}", role=role)
                link(account)
                response = self.client.post(
                    self.account_url("edit", account),
                    {"username": account.username, "role": User.Role.SECRETARY},
                )
                self.assertFormError(
                    response.context["form"], "role",
                    "The role cannot change because this account is linked to protected records.",
                )
                account.refresh_from_db()
                self.assertEqual(account.role, role)
                self.assertEqual(account.session_version, 0)
                self.assertNotContains(response, "Private message")

    def test_linked_patient_can_be_edited_and_deactivated_without_transferring_ownership(self):
        other_account = User.objects.create_user(username="other_patient", role=User.Role.PATIENT)
        other_file = Patient.objects.create(user=other_account)
        self.assertRedirects(
            self.client.post(
                self.account_url("edit", self.patient),
                {
                    "username": "renamed_patient",
                    "role": User.Role.PATIENT,
                    "patient_profile": other_file.pk,
                },
            ),
            self.users_url,
        )
        for action in ("deactivate", "activate"):
            self.client.post(self.account_url(action, self.patient))
        self.patient_file.refresh_from_db()
        other_file.refresh_from_db()
        self.assertEqual(self.patient_file.user_id, self.patient.pk)
        self.assertEqual(other_file.user_id, other_account.pk)
        patient_client = Client()
        self.patient.refresh_from_db()
        patient_client.force_login(self.patient)
        own_url = reverse("patients:detail", args=[self.patient_file.pk])
        other_url = reverse("patients:detail", args=[other_file.pk])
        self.assertEqual(patient_client.get(own_url).status_code, 200)
        self.assertEqual(patient_client.get(other_url).status_code, 403)

    def test_stale_patient_cannot_automatically_link_a_patient_file_after_role_change(self):
        account = User.objects.create_user(username="unlinked_patient", role=User.Role.PATIENT)
        self.assertRedirects(
            self.client.post(
                self.account_url("edit", account), {"username": account.username, "role": User.Role.DOCTOR}
            ), self.users_url,
        )
        with self.assertRaises(PermissionDenied):
            request_appointment(date=timezone.localdate(), start_time=time(10), requester=account)
        self.assertFalse(Patient.objects.filter(user=account).exists())

    def test_patient_file_form_rejects_repurposed_account_from_stale_selection(self):
        account = User.objects.create_user(username="unlinked_patient", role=User.Role.PATIENT)
        self.assertRedirects(
            self.client.post(
                self.account_url("edit", account),
                {"username": account.username, "role": User.Role.SECRETARY},
            ),
            self.users_url,
        )
        self.client.force_login(self.doctor)
        response = self.client.post(
            reverse("patients:create"),
            {"user": account.pk, "first_name": "Test", "last_name": "Patient"},
        )
        self.assertIn("user", response.context["form"].errors)
        self.assertFalse(Patient.objects.filter(user=account).exists())

    def test_deactivation_blocks_login_and_closes_open_agenda_and_messaging_streams(self):
        account_client = Client()
        signed_in = account_client.post(
            reverse("accounts:login"), {"username": self.doctor.username, "password": self.password}
        )
        self.assertRedirects(signed_in, reverse("accounts:dashboard"))
        conversation = Conversation.objects.create()
        conversation.participants.add(self.doctor, self.secretary)
        agenda_url = reverse("agenda:live_updates", query={"since": timezone.now().isoformat()})
        thread_url = reverse("messaging:thread_events", args=[conversation.pk])
        responses = [account_client.get(url) for url in (agenda_url, thread_url)]
        for response in responses:
            self.addCleanup(response.close)
        streams = [iter(response.streaming_content) for response in responses]
        for stream in streams:
            self.assertEqual(next(stream), b": connected\n\n")
        Message.objects.create(
            conversation=conversation, sender=self.secretary, body="Unread private message"
        )
        Appointment.objects.create(
            patient=self.patient_file, date=timezone.localdate(), start_time=time(14)
        )

        self.assertRedirects(
            self.client.post(self.account_url("deactivate", self.doctor)), self.users_url
        )
        for stream in streams:
            with self.assertRaises(StopIteration):
                next(stream)
        for url in (self.users_url, reverse("patients:list"), agenda_url, thread_url):
            response = account_client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.url.startswith(reverse("accounts:login")))
        self.assertEqual(
            account_client.post(reverse("messaging:compose"), {"body": "forged"}).status_code, 302
        )
        fresh_client = Client()
        response = fresh_client.post(
            reverse("accounts:login"), {"username": self.doctor.username, "password": self.password}
        )
        self.assertContains(response, "Invalid username or password.")
        self.assertNotIn("_auth_user_id", fresh_client.session)

    def test_reactivation_never_restores_old_session_or_open_stream(self):
        account_client = Client()
        account_client.force_login(self.doctor)
        response = account_client.get(
            reverse("agenda:live_updates", query={"since": timezone.now().isoformat()})
        )
        self.addCleanup(response.close)
        stream = iter(response.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")
        for action in ("deactivate", "activate"):
            self.client.post(self.account_url(action, self.doctor))
        with self.assertRaises(StopIteration):
            next(stream)
        self.assertEqual(account_client.get(reverse("patients:list")).status_code, 302)
        self.assertNotIn("_auth_user_id", account_client.session)
        response = account_client.post(
            reverse("accounts:login"), {"username": self.doctor.username, "password": self.password}
        )
        self.assertRedirects(response, reverse("accounts:dashboard"))
        self.assertEqual(account_client.get(reverse("patients:list")).status_code, 200)

    def test_role_changes_revoke_existing_sessions_even_if_role_is_restored(self):
        account_client = Client()
        account_client.force_login(self.secretary)
        for role in (User.Role.DOCTOR, User.Role.SECRETARY):
            self.assertRedirects(
                self.client.post(
                    self.account_url("edit", self.secretary),
                    {"username": self.secretary.username, "role": role},
                ), self.users_url,
            )
        response = account_client.get(reverse("agenda:requests"))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", account_client.session)

    def test_admin_cannot_read_clinical_data_or_private_messages(self):
        conversation = Conversation.objects.create()
        conversation.participants.add(self.admin, self.doctor)
        message = Message.objects.create(
            conversation=conversation, sender=self.doctor, body="Private clinical conversation"
        )
        paths = (
            reverse("patients:detail", args=[self.patient_file.pk]),
            reverse("agenda:view"),
            reverse("agenda:live_updates", query={"since": timezone.now().isoformat()}),
            reverse("dossiers:reports"),
            reverse("dossiers:patient_history", args=[self.patient_file.pk]),
            reverse("dossiers:prescriptions"),
            reverse("messaging:inbox"),
            reverse("messaging:thread", args=[conversation.pk]),
            reverse("messaging:thread_events", args=[conversation.pk]),
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)
        ack_url = reverse("messaging:thread_acknowledge", args=[conversation.pk])
        self.assertEqual(self.client.post(ack_url, {"message_ids": [message.pk]}).status_code, 403)
        response = self.client.get(self.users_url)
        self.assertNotContains(response, self.patient_file.medical_notes)
        self.assertNotContains(response, message.body)

    def test_user_management_messages_in_english_and_french(self):
        cases = (
            ("en", "New user account", "Inactive", "User account created.",
             "The role cannot change because this account is linked to protected records."),
            ("fr", "Nouveau compte utilisateur", "Inactif", "Compte utilisateur créé.",
             "Le rôle ne peut pas être modifié, car ce compte est lié à des données protégées."),
        )
        User.objects.create_user(username="inactive_patient", role=User.Role.PATIENT, is_active=False)
        for lang, title, inactive, success, access_error in cases:
            with self.subTest(lang=lang):
                self.client.cookies["django_language"] = lang
                response = self.client.get(self.create_url)
                self.assertContains(response, title)
                self.assertEqual(
                    str(response.context["form"].fields["username"].label),
                    "Username" if lang == "en" else "Identifiant",
                )
                self.assertContains(self.client.get(self.users_url), f">{inactive}</span>")
                self.assertContains(
                    self.client.post(self.create_url, self.creation_data(f"language_{lang}"), follow=True),
                    success,
                )
                response = self.client.post(
                    self.account_url("edit", self.patient),
                    {"username": self.patient.username, "role": User.Role.DOCTOR},
                )
                self.assertFormError(response.context["form"], "role", access_error)
