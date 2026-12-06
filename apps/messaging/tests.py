from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.messaging.models import Conversation, Message

User = get_user_model()


class MessagingTests(TestCase):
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

        cls.thread_doctor_a, _ = Conversation.direct(cls.doctor, cls.patient_a)
        Message.objects.create(
            conversation=cls.thread_doctor_a,
            sender=cls.doctor,
            body="Bonjour Alice, message prive medecin",
        )
        cls.thread_doctor_b, _ = Conversation.direct(cls.doctor, cls.patient_b)
        Message.objects.create(
            conversation=cls.thread_doctor_b,
            sender=cls.doctor,
            body="Bonjour Bruno, message prive medecin B",
        )

    def test_login_required(self):
        response = self.client.get(reverse("messaging:inbox"))
        self.assertRedirects(
            response,
            f'{reverse("accounts:login")}?next={reverse("messaging:inbox")}',
        )

    def test_inbox_shows_only_my_conversations(self):
        """US-16 / RG-11."""
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("messaging:inbox"))
        self.assertContains(response, "doc")
        self.assertNotContains(response, "pat_b")
        self.assertNotContains(response, "message prive medecin B")

    def test_participant_can_read_and_post(self):
        """US-15 / US-16."""
        self.client.force_login(self.patient_a)
        response = self.client.get(
            reverse("messaging:thread", args=[self.thread_doctor_a.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "message prive medecin")
        self.assertContains(response, "data-live-thread")
        self.assertContains(response, "data-unread-message")
        self.assertIsNone(self.thread_doctor_a.messages.get().read_at)

        self.client.post(
            reverse("messaging:thread", args=[self.thread_doctor_a.pk]),
            {"body": "Reponse de Alice"},
        )
        self.assertTrue(
            Message.objects.filter(
                conversation=self.thread_doctor_a,
                sender=self.patient_a,
                body="Reponse de Alice",
            ).exists()
        )

    def test_sse_delivers_new_messages_without_marking_them_read(self):
        self.client.force_login(self.patient_a)
        cursor = self.thread_doctor_a.messages.order_by("-pk").first().pk
        response = self.client.get(
            reverse(
                "messaging:thread_events",
                args=[self.thread_doctor_a.pk],
            ),
            {"after": cursor},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/event-stream")

        stream = iter(response.streaming_content)
        try:
            self.assertEqual(next(stream), b": connected\n\n")
            message = Message.objects.create(
                conversation=self.thread_doctor_a,
                sender=self.doctor,
                body="New live update",
            )
            event = next(stream)
            self.assertIn(b"event: message", event)
            self.assertIn(str(message.pk).encode(), event)
            self.assertIn(b"New live update", event)
            message.refresh_from_db()
            self.assertIsNone(message.read_at)
        finally:
            response.close()

    def _open_message_stream(self):
        self.client.force_login(self.patient_a)
        url = reverse("messaging:thread_events", args=[self.thread_doctor_a.pk])
        cursor = self.thread_doctor_a.messages.latest("pk").pk
        response = self.client.get(url, {"after": cursor})
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        stream = iter(response.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")
        return stream, url, str(cursor), response

    def _post_live_message(self, body):
        return Message.objects.create(
            conversation=self.thread_doctor_a, sender=self.doctor, body=body
        )

    def _assert_message_stream_ends(self, stream):
        message = self._post_live_message("Private update after revocation")
        with self.assertRaises(StopIteration):
            next(stream)
        message.refresh_from_db()
        self.assertIsNone(message.read_at)

    def test_message_stream_ends_after_logout_and_old_session_cannot_reconnect(self):
        stream, url, cursor, _response = self._open_message_stream()
        stale_client = Client()
        cookie = settings.SESSION_COOKIE_NAME
        stale_client.cookies[cookie] = self.client.cookies[cookie].value
        logout = self.client.post(reverse("accounts:logout"))
        self.assertEqual(logout.status_code, 302)

        self._assert_message_stream_ends(stream)
        response = stale_client.get(url, HTTP_LAST_EVENT_ID=cursor)
        self.assertRedirects(response, f'{reverse("accounts:login")}?next={url}')

    def test_message_stream_ends_after_account_deactivation(self):
        stream, url, cursor, _response = self._open_message_stream()
        User.objects.filter(pk=self.patient_a.pk).update(is_active=False)

        self._assert_message_stream_ends(stream)
        response = self.client.get(url, HTTP_LAST_EVENT_ID=cursor)
        self.assertRedirects(response, f'{reverse("accounts:login")}?next={url}')

    def test_message_stream_ends_after_membership_removal(self):
        stream, url, cursor, _response = self._open_message_stream()
        self.thread_doctor_a.participants.remove(self.patient_a)

        self._assert_message_stream_ends(stream)
        response = self.client.get(url, HTTP_LAST_EVENT_ID=cursor)
        self.assertEqual(response.status_code, 403)

    def test_message_stream_ends_after_role_changes_to_admin(self):
        stream, url, cursor, _response = self._open_message_stream()
        User.objects.filter(pk=self.patient_a.pk).update(role=User.Role.ADMIN)

        self._assert_message_stream_ends(stream)
        response = self.client.get(url, HTTP_LAST_EVENT_ID=cursor)
        self.assertEqual(response.status_code, 403)

    def test_message_stream_rechecks_membership_between_buffered_events(self):
        stream, _url, _cursor, _response = self._open_message_stream()
        first = self._post_live_message("First live message")
        second = self._post_live_message("Second live message")
        self.assertIn(b"First live message", next(stream))
        url = reverse("messaging:thread_acknowledge", args=[self.thread_doctor_a.pk])
        response = self.client.post(url, {"message_ids": [first.pk]})
        self.assertEqual(response.status_code, 204)

        self.thread_doctor_a.participants.remove(self.patient_a)
        with self.assertRaises(StopIteration):
            next(stream)
        response = self.client.post(url, {"message_ids": [second.pk]})
        self.assertEqual(response.status_code, 403)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertIsNotNone(first.read_at)
        self.assertIsNone(second.read_at)

    def test_reconnected_stream_does_not_mark_replayed_messages_read(self):
        stream, url, _cursor, response = self._open_message_stream()
        first = self._post_live_message("First connection")
        self.assertIn(b"First connection", next(stream))
        response.close()
        replayed = self._post_live_message("Replay after reconnect")

        response = self.client.get(url, HTTP_LAST_EVENT_ID=str(first.pk))
        self.addCleanup(response.close)
        stream = iter(response.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")
        self.assertIn(b"Replay after reconnect", next(stream))
        first.refresh_from_db()
        replayed.refresh_from_db()
        self.assertIsNone(first.read_at)
        self.assertIsNone(replayed.read_at)

    def test_acknowledgment_requires_csrf_and_updates_only_listed_incoming_messages(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.patient_a)
        pk = self.thread_doctor_a.pk
        url = reverse("messaging:thread_acknowledge", args=[pk])
        acknowledged = self.thread_doctor_a.messages.get()
        incoming = self._post_live_message("Second displayed message")
        undisplayed = self._post_live_message("Below the viewport")
        own = Message.objects.create(
            conversation=self.thread_doctor_a, sender=self.patient_a, body="My reply"
        )
        data = {"message_ids": [acknowledged.pk, incoming.pk, own.pk]}
        self.assertEqual(client.get(reverse("messaging:thread", args=[pk])).status_code, 200)
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(url, data).status_code, 403)
        acknowledged.refresh_from_db()
        self.assertIsNone(acknowledged.read_at)

        csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
        response = client.post(url, data, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 204)
        for message in (acknowledged, incoming, undisplayed, own):
            message.refresh_from_db()
        self.assertIsNotNone(acknowledged.read_at)
        self.assertIsNotNone(incoming.read_at)
        self.assertIsNone(undisplayed.read_at)
        self.assertIsNone(own.read_at)

        first_read_at = acknowledged.read_at
        self.assertEqual(client.post(url, data, HTTP_X_CSRFTOKEN=csrf).status_code, 204)
        acknowledged.refresh_from_db()
        self.assertEqual(acknowledged.read_at, first_read_at)

    def test_anonymous_inactive_admin_and_nonparticipant_cannot_acknowledge(self):
        message = self.thread_doctor_a.messages.get()
        url = reverse("messaging:thread_acknowledge", args=[self.thread_doctor_a.pk])
        data = {"message_ids": [message.pk]}
        self.assertRedirects(
            self.client.post(url, data), f'{reverse("accounts:login")}?next={url}'
        )
        for user in (self.patient_b, self.admin):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                self.assertEqual(self.client.post(url, data).status_code, 403)

        self.client.force_login(self.patient_a)
        User.objects.filter(pk=self.patient_a.pk).update(is_active=False)
        self.assertRedirects(
            self.client.post(url, data), f'{reverse("accounts:login")}?next={url}'
        )
        message.refresh_from_db()
        self.assertIsNone(message.read_at)

    def test_acknowledgment_rejects_ids_from_another_conversation(self):
        first = Message.objects.create(
            conversation=self.thread_doctor_a, sender=self.patient_a, body="Thread A"
        )
        foreign = Message.objects.create(
            conversation=self.thread_doctor_b, sender=self.patient_b, body="Thread B"
        )
        self.client.force_login(self.doctor)
        url = reverse("messaging:thread_acknowledge", args=[self.thread_doctor_a.pk])
        response = self.client.post(url, {"message_ids": [first.pk, foreign.pk]})
        self.assertEqual(response.status_code, 400)
        first.refresh_from_db()
        foreign.refresh_from_db()
        self.assertIsNone(first.read_at)
        self.assertIsNone(foreign.read_at)

    def test_non_participant_is_forbidden(self):
        """US-17 / RG-11: patient B cannot open the thread of patient A."""
        self.client.force_login(self.patient_b)
        response = self.client.get(
            reverse("messaging:thread", args=[self.thread_doctor_a.pk])
        )
        self.assertEqual(response.status_code, 403)
        event_response = self.client.get(
            reverse(
                "messaging:thread_events",
                args=[self.thread_doctor_a.pk],
            )
        )
        self.assertEqual(event_response.status_code, 403)

    def test_admin_has_no_access_to_messaging(self):
        """RG-12 / matrix: « Messagerie — Admin : sans accès au contenu »."""
        self.client.force_login(self.admin)
        for url in (
            reverse("messaging:inbox"),
            reverse("messaging:compose"),
            reverse("messaging:thread", args=[self.thread_doctor_a.pk]),
            reverse(
                "messaging:thread_events",
                args=[self.thread_doctor_a.pk],
            ),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_secretary_and_doctor_can_talk(self):
        conversation, created = Conversation.direct(
            self.secretary, self.doctor
        )
        self.assertTrue(created)
        self.client.force_login(self.secretary)
        self.client.post(
            reverse("messaging:thread", args=[conversation.pk]),
            {"body": "Planning du jour"},
        )
        self.assertEqual(
            conversation.messages.filter(sender=self.secretary).count(), 1
        )

    def test_conversation_is_reused_between_the_same_pair(self):
        second, created = Conversation.direct(self.doctor, self.patient_a)
        self.assertFalse(created)
        self.assertEqual(second.pk, self.thread_doctor_a.pk)

    def test_patient_cannot_write_to_another_patient(self):
        """Authorised recipients only (US-15)."""
        self.client.force_login(self.patient_a)
        response = self.client.post(
            reverse("messaging:compose"),
            {
                "recipient": self.patient_b.pk,
                "body": "cross patient message",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select a valid choice")
        self.assertFalse(
            Message.objects.filter(body="cross patient message").exists()
        )

    def test_patient_cannot_start_a_conversation_with_another_patient(self):
        self.client.force_login(self.patient_a)

        response = self.client.post(
            reverse("messaging:start", args=[self.patient_b.pk])
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            Conversation.objects.filter(participants=self.patient_a)
            .filter(participants=self.patient_b)
            .exists()
        )

    def test_user_cannot_start_a_conversation_with_self(self):
        self.client.force_login(self.doctor)
        initial_count = Conversation.objects.filter(
            participants=self.doctor
        ).count()

        response = self.client.post(
            reverse("messaging:start", args=[self.doctor.pk])
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            Conversation.objects.filter(participants=self.doctor).count(),
            initial_count,
        )

    def test_cannot_send_a_message_to_the_administrator(self):
        self.client.force_login(self.doctor)
        response = self.client.post(
            reverse("messaging:compose"),
            {"recipient": self.admin.pk, "body": "should not pass"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Message.objects.filter(body="should not pass").exists()
        )

    def test_inactive_accounts_are_excluded_from_recipient_choices(self):
        User.objects.filter(pk=self.secretary.pk).update(is_active=False)
        self.client.force_login(self.patient_a)
        response = self.client.get(reverse("messaging:compose"))
        choices = response.context["form"].fields["recipient"].queryset
        self.assertIn(self.doctor, choices)
        self.assertNotIn(self.secretary, choices)

    def test_crafted_compose_and_shortcut_requests_cannot_target_inactive_account(self):
        User.objects.filter(pk=self.secretary.pk).update(is_active=False)
        self.client.force_login(self.patient_a)
        response = self.client.post(
            reverse("messaging:compose"),
            {"recipient": self.secretary.pk, "body": "Should not be sent"},
            HTTP_ACCEPT_LANGUAGE="fr",
        )
        self.assertContains(response, "Ce destinataire ne peut pas recevoir vos messages")
        response = self.client.post(
            reverse("messaging:start", args=[self.secretary.pk]),
            HTTP_ACCEPT_LANGUAGE="fr",
        )
        self.assertContains(
            response, "Un destinataire ne peut pas recevoir vos messages", status_code=403
        )
        self.assertFalse(self.secretary.conversations.exists())
        self.assertFalse(Message.objects.filter(body="Should not be sent").exists())

    def test_active_participant_can_read_but_not_reply_to_inactive_account(self):
        User.objects.filter(pk=self.doctor.pk).update(is_active=False)
        self.client.force_login(self.patient_a)
        url = reverse("messaging:thread", args=[self.thread_doctor_a.pk])
        self.assertContains(self.client.get(url), "Bonjour Alice, message prive medecin")
        response = self.client.post(url, {"body": "Reply to inactive doctor"})
        self.assertContains(response, "A recipient cannot currently receive messages from you.")
        self.assertContains(response, "Bonjour Alice, message prive medecin")
        self.assertEqual(self.thread_doctor_a.messages.count(), 1)

    def test_changed_roles_block_replies_without_removing_history(self):
        url = reverse("messaging:thread", args=[self.thread_doctor_a.pk])
        self.client.force_login(self.patient_a)
        for role in (User.Role.PATIENT, User.Role.ADMIN):
            with self.subTest(role=role):
                User.objects.filter(pk=self.doctor.pk).update(role=role)
                response = self.client.post(url, {"body": "Reply to changed role"})
                self.assertContains(
                    response, "A recipient cannot currently receive messages from you."
                )
                self.assertContains(response, "Bonjour Alice, message prive medecin")
                self.assertEqual(self.thread_doctor_a.messages.count(), 1)

        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_compose_rechecks_eligibility_after_opening_conversation(self):
        self.client.force_login(self.patient_a)
        direct = Conversation.direct

        def open_then_deactivate(sender, recipient):
            result = direct(sender, recipient)
            User.objects.filter(pk=recipient.pk).update(is_active=False)
            return result

        with patch.object(Conversation, "direct", side_effect=open_then_deactivate):
            response = self.client.post(
                reverse("messaging:compose"),
                {"recipient": self.secretary.pk, "body": "Stale recipient choice"},
            )
        self.assertContains(response, "A recipient cannot currently receive messages from you.")
        self.assertFalse(self.secretary.conversations.exists())
        self.assertFalse(Message.objects.filter(body="Stale recipient choice").exists())

    def test_history_is_chronological(self):
        """US-16."""
        Message.objects.create(
            conversation=self.thread_doctor_a,
            sender=self.patient_a,
            body="Deuxieme message",
        )
        self.client.force_login(self.patient_a)
        response = self.client.get(
            reverse("messaging:thread", args=[self.thread_doctor_a.pk])
        )
        content = response.content.decode()
        self.assertLess(
            content.index("message prive medecin"),
            content.index("Deuxieme message"),
        )
