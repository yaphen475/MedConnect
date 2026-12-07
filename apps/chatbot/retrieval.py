import logging
import re
import unicodedata

from django.conf import settings
from django.utils.translation import get_language, gettext

from apps.chatbot import conversation, generator
from apps.chatbot.knowledge import DOCS, FALLBACK, INTRO, REFUSAL, Role
from apps.chatbot.safety import is_medical_request


logger = logging.getLogger(__name__)
WORDS = re.compile(r"[a-z0-9]+")
CLAUSE_BOUNDARIES = re.compile(r"[;,.?!\n]+|\b(?:and|et|ainsi que)\b")
FILLER = frozenset(
    (
        "a about am an any are as at be by can could did do does for from had has "
        "have hello hi how i if in is it its like me my of on or our please s should "
        "some "
        "tell thank thanks that the their there these they this to use was what "
        "which will with would you your "
        "afin ai au aux avec bonjour ca ce ces cet cette comment d dans de des "
        "dites du elle en est il j je l la le les leur lui m ma me merci mes moi "
        "mon ne nos notre nous on oubien par pas peut peuvent pouvez pour puis "
        "qu que quel quelle quelles quels s sa se ses si sont son souhaite souhaiterais "
        "sur svp t te un une veuillez veut vos votre voudriez voudrais vous y"
    ).split()
)


def _normalize(question):
    normalized = unicodedata.normalize("NFKD", question.casefold().replace("œ", "oe"))
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = re.sub(r"[-‐‑–—'’]", " ", normalized)
    normalized = re.sub(r"\brendez\s+vous\b", "rdv", normalized)
    normalized = re.sub(r"\bcomptes?\s+rendus?\b", "rapport", normalized)
    normalized = re.sub(r"\bget\s+in\s+touch\b", "contact", normalized)
    return re.sub(
        r"\b(open(?:ing)?|ouvr(?:e|ez)|ouverture)\s+"
        r"(?:and|et(?:\s+de)?)\s+(?:clos(?:e|ing)|ferm(?:e|ez|eture))\b",
        r"\1",
        normalized,
    )


def _clauses(question):
    return [
        " ".join(words)
        for clause in CLAUSE_BOUNDARIES.split(_normalize(question))
        if (words := WORDS.findall(clause))
    ]


def _score(doc, terms):
    if not terms <= doc["terms"]:
        return 0
    return max(
        (
            sum(len(terms & group) for group in rule)
            for rule in doc["signals"]
            if all(terms & group for group in rule)
        ),
        default=0,
    )


def _best_document(terms):
    matches = [
        (score, doc) for doc in DOCS if (score := _score(doc, terms))
    ]
    matches.sort(key=lambda match: match[0], reverse=True)
    if not matches or (len(matches) > 1 and matches[0][0] == matches[1][0]):
        return None
    return matches[0][1]


def retrieve(question, limit=3, *, role=Role.PATIENT):
    _, clauses = conversation.strip_greeting(_clauses(question))
    return _retrieve(clauses, role, limit)


def _retrieve(clauses, role, limit=3):
    documents = {}
    for clause in clauses:
        terms = set(clause.split()) - FILLER
        if not terms:
            continue
        doc = _best_document(terms)
        if doc is None:
            return []
        content = doc["content"].get(role, doc["content"].get(None))
        if content is None:
            return []
        documents[doc["id"]] = {
            "id": doc["id"],
            "title": str(doc["title"]),
            "content": str(content),
        }

    return list(documents.values()) if len(documents) <= limit else []


def answer(question, *, role=Role.PATIENT):
    greeted, clauses = conversation.strip_greeting(_clauses(question))
    if is_medical_request(clauses):
        return _result(str(REFUSAL), refused=True)

    if text := conversation.reply(clauses, greeted=greeted, role=role):
        return _result(text, mode="predefined")

    documents = _retrieve(clauses, role)
    if not documents:
        return _result(str(FALLBACK))

    if settings.CHATBOT_RAG_ENABLED:
        return _generate_answer(question, role, documents)
    return _documentary_answer(documents, mode="documentary")


def _generate_answer(question, role, documents):
    if generator.contains_unsafe_text(question):
        return _result(str(FALLBACK))
    if any(
        generator.contains_unsafe_text(doc["title"])
        or generator.contains_unsafe_text(doc["content"])
        or is_medical_request(_clauses(doc["content"]))
        for doc in documents
    ):
        logger.warning("Local RAG abstained: unsafe_passage")
        return _generation_abstention()

    language = "fr" if (get_language() or "en").split("-")[0] == "fr" else "en"
    try:
        candidate = generator.generate(
            question=question, language=language, role=role, passages=documents
        )
        text, cited = generator.validate(candidate, documents)
    except generator.GenerationUnavailable:
        return _documentary_answer(documents, mode="documentary_fallback")
    except generator.RejectedGeneration:
        return _generation_abstention()

    if is_medical_request(_clauses(text)):
        logger.warning("Local RAG abstained: medical_answer")
        return _generation_abstention()
    return _result(text, cited, mode="generated")


def _generation_abstention():
    return _result(
        gettext("The local model did not return a verifiable answer from the cabinet documents.")
    )


def _documentary_answer(documents, *, mode):
    text = "\n\n".join([str(INTRO), *(doc["content"] for doc in documents)])
    return _result(text, documents, mode=mode)


def _result(text, documents=(), *, refused=False, mode=None):
    return {
        "text": text,
        "sources": [doc["title"] for doc in documents],
        "source_ids": [doc["id"] for doc in documents],
        "refused": refused,
        "mode": mode,
    }
