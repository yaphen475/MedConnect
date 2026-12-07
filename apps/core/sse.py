import json
import time
from types import SimpleNamespace

from django.contrib.auth import get_user
from django.db import close_old_connections
from django.http import StreamingHttpResponse


POLL_INTERVAL_SECONDS = 1
HEARTBEAT_INTERVAL_SECONDS = 5


def encode_event(data, event, event_id):
    lines = [f"id: {event_id}", f"event: {event}"]
    lines.append(f"data: {json.dumps(data, ensure_ascii=False)}")
    return "\n".join(lines) + "\n\n"


def event_stream(poll_events, is_authorized):
    try:
        close_old_connections()
        if not is_authorized(verify_resource=True):
            return
        yield ": connected\n\n"
        last_heartbeat = time.monotonic()
        while True:
            close_old_connections()
            if not is_authorized(verify_resource=False):
                return
            events = poll_events()
            if events is None:
                return
            for data, event, event_id in events:
                chunk = encode_event(data, event, event_id)
                if not is_authorized(verify_resource=True):
                    return
                yield chunk
                last_heartbeat = time.monotonic()

            if time.monotonic() - last_heartbeat >= HEARTBEAT_INTERVAL_SECONDS:
                yield ": keep-alive\n\n"
                last_heartbeat = time.monotonic()

            time.sleep(POLL_INTERVAL_SECONDS)
    finally:
        close_old_connections()


def streaming_response(request, poll_events, *, can_access=None):
    session_key = request.session.session_key
    session_store = type(request.session)
    user_id = request.user.pk
    role = request.user.role

    def is_authorized(*, verify_resource):
        if not session_key:
            return False
        session = session_store(session_key=session_key)
        user = get_user(SimpleNamespace(session=session))
        return (
            session.session_key == session_key
            and user.is_authenticated
            and user.is_active
            and user.pk == user_id
            and user.role == role
            and (not verify_resource or can_access is None or can_access(user))
        )

    response = StreamingHttpResponse(
        event_stream(poll_events, is_authorized),
        content_type="text/event-stream",
    )
    response["Cache-Control"] = "no-cache, no-transform"
    response["X-Accel-Buffering"] = "no"
    return response
