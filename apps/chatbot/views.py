from django.contrib import messages
from django.shortcuts import render
from django.utils.translation import gettext
from django.views.decorators.http import require_POST

from apps.chatbot import retrieval
from apps.chatbot.conversation import EXAMPLES
from apps.core.permissions import role_required

HISTORY_KEY = "chatbot_history"
MAX_HISTORY = 20
MAX_QUESTION_LENGTH = 300


@role_required("DOCTOR", "SECRETARY", "PATIENT", "ADMIN")
def chat(request):
    history = [
        entry if "source_ids" in entry else {**entry, "sources": entry["sources"][:1]}
        for entry in request.session.get(HISTORY_KEY, [])
    ]

    if request.method == "POST":
        submitted_question = request.POST.get("question", "")
        question = submitted_question.strip()
        if not question:
            messages.warning(request, gettext("Please type a question."))
        elif len(submitted_question) > MAX_QUESTION_LENGTH:
            messages.warning(
                request,
                gettext("Please keep your question to %(limit)s characters or fewer.")
                % {"limit": MAX_QUESTION_LENGTH},
            )
        else:
            result = retrieval.answer(question, role=request.user.role)
            history.append(
                {
                    "question": question,
                    "answer": result["text"],
                    "sources": result["sources"],
                    "source_ids": result["source_ids"],
                    "refused": result["refused"],
                    "mode": result["mode"],
                }
            )
            history = history[-MAX_HISTORY:]
            request.session[HISTORY_KEY] = history

    return render(request, "chatbot/chat.html", _context(request, history))


def _context(request, history):
    return {
        "history": history,
        "examples": EXAMPLES[request.user.role],
        "max_question_length": MAX_QUESTION_LENGTH,
        "section": "chatbot",
    }


@role_required("DOCTOR", "SECRETARY", "PATIENT", "ADMIN")
@require_POST
def clear(request):
    request.session.pop(HISTORY_KEY, None)
    return render(
        request, "chatbot/chat.html", _context(request, [])
    )
