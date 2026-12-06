from contextlib import contextmanager
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import OperationalError, models, transaction
from django.db.models import Count, F
from django.utils.translation import gettext as _


class Conversation(models.Model):
    """US-15 / US-16 / US-17: internal messaging between authorised users.

    The technical administrator never appears in a conversation (RG-11 /
    « Messagerie — Admin : sans accès au contenu »).
    """

    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="conversations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        names = ", ".join(
            self.participants.values_list("username", flat=True)
        )
        return f"Conversation ({names})"

    @classmethod
    @contextmanager
    def serialized_write(cls):
        try:
            with transaction.atomic():
                cls.objects.filter(pk__isnull=True).update(updated_at=F("updated_at"))
                yield
        except OperationalError as error:
            code = getattr(error.__cause__, "sqlite_errorcode", None)
            if code is None or (code & 0xFF) not in (SQLITE_BUSY, SQLITE_LOCKED):
                raise
            raise ValidationError(
                _("The conversation is busy. Please try again."),
                code="conversation_busy",
            ) from error

    @classmethod
    def direct(cls, user_a, user_b):
        if user_a.pk is None or user_b.pk is None or user_a.pk == user_b.pk:
            raise ValueError("A direct conversation requires two different saved users.")
        with cls.serialized_write():
            conversation = (
                cls.objects.annotate(participant_count=Count("participants", distinct=True))
                .filter(participant_count=2, participants=user_a)
                .filter(participants=user_b)
                .order_by("-updated_at", "pk")
                .first()
            )
            if conversation is not None:
                return conversation, False
            conversation = cls.objects.create()
            conversation.participants.set([user_a, user_b])
            return conversation, True

    def is_participant(self, user):
        return self.participants.filter(pk=user.pk).exists()

    def other_participants(self, user):
        return self.participants.exclude(pk=user.pk)

    @property
    def last_message(self):
        return self.messages.order_by("-sent_at").first()


class Message(models.Model):
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_messages",
    )
    body = models.TextField()
    sent_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sent_at"]  # US-16: chronological history

    def __str__(self):
        return f"{self.sender} → {self.sent_at:%d/%m %H:%M}"
