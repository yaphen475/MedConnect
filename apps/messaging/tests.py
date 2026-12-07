from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from sqlite3 import SQLITE_BUSY_SNAPSHOT, SQLITE_IOERR
from sqlite3 import OperationalError as SQLiteOperationalError
from threading import Event, current_thread
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.db import OperationalError, connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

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

    def test_inbox_loads_only_latest_messages_with_bounded_queries(self):
        self.client.force_login(self.patient_a)
        url = reverse("messaging:inbox")
        original_thread = self.thread_doctor_a
        unread = original_thread.messages.get()
        outgoing = Message.objects.create(
            conversation=original_thread, sender=self.patient_a, body="My latest household update"
        )
        older = Message.objects.create(
            conversation=original_thread, sender=self.doctor, body="Backdated private message"
        )
        Message.objects.filter(pk=older.pk).update(sent_at=unread.sent_at - timedelta(days=1))

        with self.assertNumQueries(5):
            small = self.client.get(url, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(small, "My conversations")
        self.assertContains(small, "You:</span> My latest household update")

        new_threads = []
        for index in range(7):
            contact = User.objects.create_user(username=f"contact-{index}", role=User.Role.SECRETARY)
            conversation, _created = Conversation.direct(self.patient_a, contact)
            new_threads.append(conversation)
            if index != 6:
                Message.objects.create(
                    conversation=conversation, sender=contact, body=f"Incoming preview {index}"
                )
        Conversation.objects.filter(pk=new_threads[0].pk).update(
            updated_at=new_threads[-1].updated_at + timedelta(seconds=1)
        )

        with patch.object(Message, "from_db", wraps=Message.from_db) as load_message:
            with self.assertNumQueries(5):
                large = self.client.get(url, HTTP_ACCEPT_LANGUAGE="fr")

        self.assertEqual(load_message.call_count, 7)
        items = large.context["conversations"]
        self.assertEqual(
            [item["conversation"] for item in items],
            [new_threads[0], *reversed(new_threads[1:]), original_thread],
        )
        self.assertEqual([person.username for person in items[0]["others"]], ["contact-0"])
        self.assertEqual(items[0]["last"].sender.username, "contact-0")
        self.assertEqual(items[-1]["last"], outgoing)
        self.assertContains(large, "Mes conversations")
        self.assertContains(large, "Vous :</span> My latest household update")
        self.assertContains(large, "Incoming preview 0")
        self.assertContains(large, "Aucun message pour le moment")
        self.assertNotContains(large, "Backdated private message")
        self.assertNotContains(large, "message prive medecin B")
        unread.refresh_from_db()
        self.assertIsNone(unread.read_at)
        thread = self.client.get(reverse("messaging:thread", args=[original_thread.pk]))
        self.assertRegex(thread.content.decode(), rf'data-message-id="{unread.pk}"\s+data-unread-message')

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

    def test_reply_rolls_back_a_late_sqlite_lock_without_automatically_retrying(self):
        self.client.force_login(self.patient_a)
        conversation = self.thread_doctor_a
        original_message = conversation.messages.get()
        original_updated_at = conversation.updated_at
        url = reverse("messaging:thread", args=[conversation.pk])
        draft = "\n  Private draft <reply> & text  \n"
        save_conversation = Conversation.save

        def lock_after_save(instance, **kwargs):
            self.assertTrue(instance.messages.filter(body=draft.strip()).exists())
            save_conversation(instance, **kwargs)
            cause = SQLiteOperationalError("database is locked")
            cause.sqlite_errorcode = SQLITE_BUSY_SNAPSHOT
            raise OperationalError("database is locked") from cause

        with patch.object(Conversation, "save", autospec=True, side_effect=lock_after_save) as save:
            response = self.client.post(url, {"body": draft}, HTTP_ACCEPT_LANGUAGE="en")

        save.assert_called_once()
        self.assertContains(response, "The conversation is busy. Please try again.")
        self.assertContains(response, f"\n{escape(draft)}</textarea>")
        self.assertEqual(response.context["last_message_id"], original_message.pk)
        self.assertEqual(conversation.messages.get().pk, original_message.pk)
        self.assertIsNone(conversation.messages.get().read_at)
        conversation.refresh_from_db()
        self.assertEqual(conversation.updated_at, original_updated_at)

    def test_reply_propagates_an_unrelated_database_error_and_rolls_back(self):
        self.client.force_login(self.patient_a)
        conversation = self.thread_doctor_a
        url = reverse("messaging:thread", args=[conversation.pk])

        def fail_conversation_update(*args, **kwargs):
            cause = SQLiteOperationalError("disk I/O error")
            cause.sqlite_errorcode = SQLITE_IOERR
            raise OperationalError("disk I/O error") from cause

        with patch.object(Conversation, "save", side_effect=fail_conversation_update):
            with self.assertRaisesMessage(OperationalError, "disk I/O error"):
                self.client.post(url, {"body": "This reply must not be persisted"})

        self.assertEqual(conversation.messages.get().sender, self.doctor)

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

    def test_idle_message_poll_checks_membership_and_changes_in_three_queries(self):
        stream, _url, _cursor, _response = self._open_message_stream()
        with patch("apps.core.sse.POLL_INTERVAL_SECONDS", 0):
            with patch("apps.core.sse.HEARTBEAT_INTERVAL_SECONDS", 0), self.assertNumQueries(3):
                self.assertEqual(next(stream), b": keep-alive\n\n")

            first = self._post_live_message("First pending update")
            second = self._post_live_message("Second pending update")
            with self.assertNumQueries(6):
                self.assertTrue(next(stream).startswith(f"id: {first.pk}\n".encode()))
            with self.assertNumQueries(3):
                self.assertTrue(next(stream).startswith(f"id: {second.pk}\n".encode()))

            self.thread_doctor_a.participants.remove(self.patient_a)
            with self.assertNumQueries(3), self.assertRaises(StopIteration):
                next(stream)

    def test_message_stream_expires_before_delivering_another_buffered_event(self):
        stream, url, _cursor, _response = self._open_message_stream()
        self._post_live_message("Before session expiry")
        pending = self._post_live_message("Private update after session expiry")
        self.assertIn(b"Before session expiry", next(stream))

        session_key = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        Session.objects.filter(session_key=session_key).update(
            expire_date=timezone.now() - timedelta(seconds=1)
        )
        with self.assertRaises(StopIteration):
            next(stream)
        pending.refresh_from_db()
        self.assertIsNone(pending.read_at)
        self.assertRedirects(self.client.get(url), f'{reverse("accounts:login")}?next={url}')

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
        stream, url, cursor, response = self._open_message_stream()
        first = self._post_live_message("First connection")
        self.assertIn(b"First connection", next(stream))
        response.close()
        replayed = self._post_live_message("Replay after reconnect")

        response = self.client.get(url, {"after": cursor}, HTTP_LAST_EVENT_ID=str(first.pk))
        self.addCleanup(response.close)
        stream = iter(response.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")
        self.assertIn(b"Replay after reconnect", next(stream))
        first.refresh_from_db()
        replayed.refresh_from_db()
        self.assertIsNone(first.read_at)
        self.assertIsNone(replayed.read_at)

    def test_new_message_stream_resumes_from_explicit_cursor_across_poll_batches(self):
        stream, url, _cursor, response = self._open_message_stream()
        messages = Message.objects.bulk_create(
            Message(conversation=self.thread_doctor_a, sender=self.doctor, body=f"Update {index}")
            for index in range(103)
        )
        for message in messages[:2]:
            self.assertTrue(next(stream).startswith(f"id: {message.pk}\n".encode()))
        response.close()

        response = self.client.get(url, {"after": messages[1].pk})
        self.addCleanup(response.close)
        resumed = iter(response.streaming_content)
        self.assertEqual(next(resumed), b": connected\n\n")
        with patch("apps.core.sse.POLL_INTERVAL_SECONDS", 0):
            for message in messages[2:102]:
                self.assertTrue(next(resumed).startswith(f"id: {message.pk}\n".encode()))
            with self.assertNumQueries(6):
                self.assertTrue(next(resumed).startswith(f"id: {messages[-1].pk}\n".encode()))
            with patch("apps.core.sse.HEARTBEAT_INTERVAL_SECONDS", 0):
                self.assertEqual(next(resumed), b": keep-alive\n\n")
                with self.assertNumQueries(3):
                    self.assertEqual(next(resumed), b": keep-alive\n\n")
        self.assertFalse(self.thread_doctor_a.messages.filter(read_at__isnull=False).exists())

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
        second, created = Conversation.direct(self.patient_a, self.doctor)
        self.assertFalse(created)
        self.assertEqual(second.pk, self.thread_doctor_a.pk)

    def test_direct_creation_does_not_reuse_a_thread_with_extra_participants(self):
        group = Conversation.objects.create()
        group.participants.set([self.doctor, self.secretary, self.patient_a])

        direct, created = Conversation.direct(self.secretary, self.patient_a)

        self.assertTrue(created)
        self.assertEqual(
            set(direct.participants.values_list("pk", flat=True)),
            {self.secretary.pk, self.patient_a.pk},
        )
        self.assertEqual(group.participants.count(), 3)

    def test_reuse_preserves_historical_duplicate_threads_and_messages(self):
        original = self.thread_doctor_a
        duplicate = Conversation.objects.create()
        duplicate.participants.set([self.patient_a, self.doctor])
        Message.objects.create(
            conversation=duplicate,
            sender=self.patient_a,
            body="Historical duplicate",
            read_at=timezone.now(),
        )
        Conversation.objects.filter(pk=duplicate.pk).update(
            updated_at=original.updated_at + timedelta(seconds=1)
        )
        pair = Conversation.objects.filter(pk__in=[original.pk, duplicate.pk])
        messages = Message.objects.filter(conversation__in=pair).order_by("pk")
        previous_conversations = list(pair.order_by("pk").values())
        previous_messages = list(messages.values())

        reused, created = Conversation.direct(self.patient_a, self.doctor)

        self.assertFalse(created)
        self.assertEqual(reused.pk, duplicate.pk)
        self.assertEqual(list(pair.order_by("pk").values()), previous_conversations)
        self.assertEqual(list(messages.values()), previous_messages)
        for conversation in pair:
            self.assertEqual(
                set(conversation.participants.values_list("pk", flat=True)),
                {self.patient_a.pk, self.doctor.pk},
            )

    def test_direct_creation_rolls_back_if_attaching_participants_fails(self):
        manager = type(self.thread_doctor_a.participants)
        attach = manager.set

        def attach_then_fail(related, users):
            attach(related, users)
            raise OperationalError("Unexpected participant write failure")

        with patch.object(manager, "set", attach_then_fail):
            with self.assertRaisesMessage(
                OperationalError, "Unexpected participant write failure"
            ):
                Conversation.direct(self.secretary, self.patient_a)

        self.assertEqual(Conversation.objects.count(), 2)
        self.assertFalse(self.secretary.conversations.exists())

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


class ConcurrentDirectConversationTests(TransactionTestCase):
    def test_locked_reply_keeps_draft_and_a_manual_retry_sends_it_once(self):
        doctor = User.objects.create_user(username="reply_doctor", role=User.Role.DOCTOR)
        patient = User.objects.create_user(username="reply_patient", role=User.Role.PATIENT)
        conversation, _created = Conversation.direct(doctor, patient)
        original = Message.objects.create(conversation=conversation, sender=doctor, body="Original")
        self.client.force_login(patient)
        url = reverse("messaging:thread", args=[conversation.pk])
        draft = "Private unsent reply"
        locked = Event()
        release = Event()

        def hold_writer():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("BEGIN IMMEDIATE")
                    try:
                        locked.set()
                        if not release.wait(5):
                            raise TimeoutError("The reply did not complete during the write lock.")
                    finally:
                        cursor.execute("ROLLBACK")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            writer = pool.submit(hold_writer)
            try:
                self.assertTrue(locked.wait(5))
                with connection.cursor() as cursor:
                    timeout = cursor.execute("PRAGMA busy_timeout").fetchone()[0]
                    cursor.execute("PRAGMA busy_timeout = 0")
                    try:
                        failed = self.client.post(url, {"body": draft}, HTTP_ACCEPT_LANGUAGE="fr")
                    finally:
                        cursor.execute(f"PRAGMA busy_timeout = {timeout}")
            finally:
                release.set()
                writer.result(timeout=5)

        self.assertContains(failed, "La conversation est en cours de modification. Veuillez réessayer.")
        self.assertContains(failed, f"\n{draft}</textarea>")
        self.assertEqual(conversation.messages.count(), 1)

        retried = self.client.post(url, {"body": draft})
        self.assertRedirects(retried, url)
        self.assertEqual(list(conversation.messages.values_list("body", flat=True)), ["Original", draft])
        reply = conversation.messages.get(sender=patient)
        self.assertIsNone(reply.read_at)

        self.client.force_login(doctor)
        events = self.client.get(
            reverse("messaging:thread_events", args=[conversation.pk]), {"after": original.pk}
        )
        self.addCleanup(events.close)
        stream = iter(events.streaming_content)
        self.assertEqual(next(stream), b": connected\n\n")
        event = next(stream)
        self.assertIn(f"id: {reply.pk}\n".encode(), event)
        self.assertIn(draft.encode(), event)
        reply.refresh_from_db()
        self.assertIsNone(reply.read_at)

    def test_compose_and_reversed_shortcut_share_one_conversation(self):
        doctor = User.objects.create_user(username="race_doctor", role=User.Role.DOCTOR)
        patient = User.objects.create_user(username="race_patient", role=User.Role.PATIENT)
        composer = Client()
        shortcut = Client()
        composer.force_login(doctor)
        shortcut.force_login(patient)
        shortcut_url = reverse("messaging:start", args=[doctor.pk])
        composer_opened = Event()
        release_composer = Event()
        test_thread = current_thread()
        direct = Conversation.direct

        def pause_composer(user_a, user_b):
            result = direct(user_a, user_b)
            if current_thread() is not test_thread:
                composer_opened.set()
                if not release_composer.wait(5):
                    raise TimeoutError("The competing request did not reach the write lock.")
            return result

        def compose():
            try:
                return composer.post(
                    reverse("messaging:compose"),
                    {"recipient": patient.pk, "body": "Original message"},
                )
            finally:
                connections.close_all()

        def release_on_write(execute, sql, params, many, context):
            if sql.startswith('UPDATE "messaging_conversation"'):
                release_composer.set()
            return execute(sql, params, many, context)

        in_memory = connection.is_in_memory_db()
        with patch.object(Conversation, "direct", side_effect=pause_composer):
            with ThreadPoolExecutor(max_workers=1) as pool:
                first = pool.submit(compose)
                try:
                    self.assertTrue(composer_opened.wait(5))
                    with connection.cursor() as cursor:
                        timeout = cursor.execute("PRAGMA busy_timeout").fetchone()[0]
                        cursor.execute("PRAGMA busy_timeout = 0")
                    try:
                        with self.assertRaises(ValidationError) as blocked:
                            Conversation.direct(patient, doctor)
                        self.assertEqual(blocked.exception.code, "conversation_busy")
                    finally:
                        with connection.cursor() as cursor:
                            cursor.execute(f"PRAGMA busy_timeout = {timeout}")
                    if in_memory:
                        second = shortcut.post(shortcut_url, HTTP_ACCEPT_LANGUAGE="fr")
                    else:
                        with connection.execute_wrapper(release_on_write):
                            second = shortcut.post(shortcut_url)
                finally:
                    release_composer.set()
                first_response = first.result(timeout=5)

        if in_memory:
            self.assertContains(second, "Veuillez réessayer.", status_code=503)
            second = shortcut.post(shortcut_url)

        conversation = Conversation.objects.get()
        expected = reverse("messaging:thread", args=[conversation.pk])
        self.assertRedirects(first_response, expected, fetch_redirect_response=False)
        self.assertRedirects(second, expected, fetch_redirect_response=False)
        self.assertEqual(
            set(conversation.participants.values_list("pk", flat=True)),
            {doctor.pk, patient.pk},
        )
        self.assertEqual(conversation.messages.get().body, "Original message")
