from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import FilteredRelation, OuterRef, Q, Subquery
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import formats, timezone
from django.utils.translation import gettext as _
from django.utils.translation import get_language, override
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.models import User
from apps.core.permissions import role_required
from apps.core.sse import streaming_response
from apps.messaging.forms import ComposeForm
from apps.messaging.models import Conversation, Message
from apps.messaging.services import STAFF_ROLES, open_direct_conversation, send_message

READ_BATCH_LIMIT = 100


@role_required(*STAFF_ROLES)
def inbox(request):
    """US-16: only the conversations of the logged-in user."""
    latest_message = (
        Message.objects.filter(conversation_id=OuterRef("pk"))
        .order_by("-sent_at")
        .values("pk")[:1]
    )
    conversations = list(
        request.user.conversations.annotate(
            latest_message_id=Subquery(latest_message)
        ).prefetch_related("participants")
    )
    previews = Message.objects.select_related("sender").in_bulk(
        conversation.latest_message_id
        for conversation in conversations
        if conversation.latest_message_id is not None
    )
    viewer_id = request.user.pk
    items = [
        {
            "conversation": conversation,
            "others": [
                person for person in conversation.participants.all() if person.pk != viewer_id
            ],
            "last": previews.get(conversation.latest_message_id),
        }
        for conversation in conversations
    ]
    context = {"conversations": items, "section": "messaging"}
    return render(request, "messaging/inbox.html", context)


@role_required(*STAFF_ROLES)
def thread(request, pk):
    """US-15 / US-16 / US-17: participants only (RG-11)."""
    conversation = get_object_or_404(Conversation, pk=pk)
    if not conversation.is_participant(request.user):
        # RG-11: no access to a conversation you do not belong to.
        raise PermissionDenied

    draft = ""
    if request.method == "POST":
        draft = request.POST.get("body", "")
        body = draft.strip()
        if body:
            try:
                send_message(conversation=conversation, sender=request.user, body=body)
            except ValidationError as error:
                messages.error(request, error.messages[0])
            else:
                return redirect("messaging:thread", pk=conversation.pk)
        else:
            messages.error(request, _("The message cannot be empty."))

    conversation_messages = conversation.messages.select_related("sender")
    last_message_id = (
        conversation.messages.order_by("-pk").values_list("pk", flat=True).first()
        or 0
    )
    context = {
        "conversation": conversation,
        "messages_list": conversation_messages,
        "last_message_id": last_message_id,
        "other_participants": conversation.other_participants(request.user),
        "draft": draft,
        "section": "messaging",
    }
    return render(request, "messaging/thread.html", context)


@role_required(*STAFF_ROLES)
@require_GET
def thread_events(request, pk):
    conversation = get_object_or_404(Conversation, pk=pk)
    if not conversation.is_participant(request.user):
        raise PermissionDenied

    raw_cursor = (
        request.headers.get("Last-Event-ID")
        or request.GET.get("after")
        or "0"
    )
    try:
        cursor = int(raw_cursor)
        if cursor < 0:
            raise ValueError
    except (TypeError, ValueError):
        return HttpResponseBadRequest(_("Invalid message cursor."))

    viewer_id = request.user.pk
    language = get_language()
    visible_conversation = Conversation.objects.filter(
        pk=conversation.pk, participants__pk=viewer_id
    )

    def poll_messages():
        nonlocal cursor
        messages = list(
            visible_conversation.annotate(
                new_message=FilteredRelation("messages", condition=Q(messages__pk__gt=cursor))
            )
            .order_by("new_message__pk")
            .values_list(
                "new_message__pk",
                "new_message__sender_id",
                "new_message__sender__username",
                "new_message__sent_at",
                "new_message__body",
            )[:100]
        )
        if not messages:
            return None
        if messages[0][0] is None:
            return []

        events = []
        with override(language):
            for message_id, sender_id, sender, sent_at, body in messages:
                events.append(
                    (
                        {
                            "id": message_id,
                            "sender_id": sender_id,
                            "sender": sender,
                            "sent_at": formats.date_format(
                                timezone.localtime(sent_at), "SHORT_DATETIME_FORMAT"
                            ),
                            "body": body,
                        },
                        "message",
                        message_id,
                    )
                )
        cursor = messages[-1][0]
        return events

    return streaming_response(
        request, poll_messages, can_access=conversation.is_participant
    )


@role_required(*STAFF_ROLES)
@require_POST
@csrf_protect
def thread_acknowledge(request, pk):
    conversation = get_object_or_404(Conversation, pk=pk)
    if not request.user.is_active or not conversation.is_participant(request.user):
        raise PermissionDenied

    raw_ids = request.POST.getlist("message_ids")
    if not 1 <= len(raw_ids) <= READ_BATCH_LIMIT:
        return HttpResponseBadRequest()
    try:
        message_ids = {int(value) for value in raw_ids}
    except ValueError:
        return HttpResponseBadRequest()
    if any(not 0 < message_id <= 2**63 - 1 for message_id in message_ids):
        return HttpResponseBadRequest()

    acknowledged = conversation.messages.filter(pk__in=message_ids)
    if acknowledged.count() != len(message_ids):
        return HttpResponseBadRequest()
    acknowledged.filter(
        read_at__isnull=True,
        conversation__participants__pk=request.user.pk,
        conversation__participants__is_active=True,
        conversation__participants__role__in=STAFF_ROLES,
    ).exclude(sender_id=request.user.pk).update(read_at=timezone.now())
    return HttpResponse(status=204)


@role_required(*STAFF_ROLES)
def compose(request):
    """US-15: pick an authorised recipient and send a first message."""
    if request.method == "POST":
        form = ComposeForm(request.POST, sender=request.user)
        if form.is_valid():
            try:
                conversation = send_message(
                    sender=request.user,
                    recipient_id=form.cleaned_data["recipient"].pk,
                    body=form.cleaned_data["body"],
                )
            except ValidationError as error:
                form.add_error("recipient", error)
            else:
                messages.success(request, _("Message sent."))
                return redirect("messaging:thread", pk=conversation.pk)
    else:
        form = ComposeForm(sender=request.user)
    return render(
        request,
        "messaging/compose.html",
        {"form": form, "section": "messaging"},
    )


@role_required(*STAFF_ROLES)
@require_POST
def start_with(request, pk):
    """Shortcut: open (or create) the conversation with this user."""
    other = get_object_or_404(User.objects.only("pk"), pk=pk)
    try:
        conversation = open_direct_conversation(sender=request.user, recipient_id=other.pk)
    except ValidationError as error:
        return HttpResponse(
            error.messages[0],
            status=503 if error.code == "conversation_busy" else 403,
            content_type="text/plain; charset=utf-8",
        )
    return redirect("messaging:thread", pk=conversation.pk)
