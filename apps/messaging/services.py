from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from apps.accounts.models import User
from apps.messaging.models import Conversation, Message

STAFF_ROLES = (User.Role.DOCTOR, User.Role.SECRETARY, User.Role.PATIENT)


def allowed_recipients(sender):
    if not sender.is_active or sender.role not in STAFF_ROLES:
        return User.objects.none()
    roles = STAFF_ROLES
    if sender.role == User.Role.PATIENT:
        roles = (User.Role.DOCTOR, User.Role.SECRETARY)
    return User.objects.filter(is_active=True, role__in=roles).exclude(pk=sender.pk)


def _active_sender(sender_id):
    sender = User.objects.filter(
        pk=sender_id, is_active=True, role__in=STAFF_ROLES
    ).first()
    if sender is None:
        raise PermissionDenied
    return sender


def _open_direct_conversation(*, sender, recipient_id):
    sender = _active_sender(sender.pk)
    recipient = allowed_recipients(sender).filter(pk=recipient_id).first()
    if recipient is None:
        raise ValidationError(_("A recipient cannot currently receive messages from you."))
    conversation, _created = Conversation.direct(sender, recipient)
    return conversation


def open_direct_conversation(*, sender, recipient_id):
    with Conversation.serialized_write():
        return _open_direct_conversation(sender=sender, recipient_id=recipient_id)


def send_message(*, sender, body, conversation=None, recipient_id=None):
    write = (
        Conversation.serialized_write() if conversation is None else transaction.atomic()
    )
    with write:
        if conversation is None:
            conversation = _open_direct_conversation(sender=sender, recipient_id=recipient_id)

        sender = _active_sender(sender.pk)
        if not conversation.is_participant(sender):
            raise PermissionDenied
        recipients = conversation.other_participants(sender)
        if not recipients.exists() or recipients.exclude(
            pk__in=allowed_recipients(sender)
        ).exists():
            raise ValidationError(_("A recipient cannot currently receive messages from you."))

        Message.objects.create(conversation=conversation, sender=sender, body=body)
        conversation.save(update_fields=["updated_at"])
        return conversation
