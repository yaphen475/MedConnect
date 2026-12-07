# Architecture and modules

MedConnect is a single Django 5.2 application served by WSGI. Django views handle HTML forms and render templates in English or French. The ORM reads and writes `db.sqlite3`, which stores accounts, sessions and application records. Django migrations define the schema. Scheduling dates and displayed appointment times use `Europe/Paris`. [Settings](../config/settings.py) · [Routes](../config/urls.py)

## Module map

| Application | Entry points | Responsibilities and access |
|---|---|---|
| `accounts` | `/login/`, `/dashboard/`, `/users/` | Sign-in, sign-out, role navigation and dashboards. The technical administrator manages accounts, roles and activation. |
| `patients` | `/patients/`, `/patients/mine/` | The doctor and secretary manage patient files. Medical notes are doctor-only. The secretary’s administrative access also omits social security numbers. Patients can read their own file. |
| `agenda` | `/agenda/`, `/agenda/slots/`, `/agenda/my/`, `/agenda/requests/` | Patients request free slots and track their own appointments. The secretary processes requests and manages bookings. The doctor reads the practice schedule. |
| `dossiers` | `/dossiers/`, `/dossiers/patient/<id>/`, `/dossiers/prescriptions/` | Doctors create demonstration reports and prescriptions and consult patient histories. Patients read their own non-voided reports and prescriptions. |
| `messaging` | `/messaging/`, `/messaging/thread/<id>/` | Internal conversations for doctors, secretaries and patients. Each thread, its read acknowledgments and its event stream require membership. |
| `chatbot` | `/chatbot/` | All four signed-in roles can ask administrative questions. The assistant selects guidance appropriate to the current role. |

The shared `apps/core` package contains the role decorator and SSE helper. Navigation reflects the role, and view checks and object filters enforce access. Django’s authentication middleware resolves sessions and its CSRF middleware protects state-changing forms. Account deactivation and permitted role changes update `session_version` in the session authentication hash. Existing sessions stop working on subsequent requests, and open streams revalidate as they poll and send. [Permissions](../apps/core/permissions.py) · [Account model](../apps/accounts/models.py) · [Account views](../apps/accounts/views.py)

## Appointments and SQLite writes

The availability service computes 30-minute slots for weekdays from 09:00 to 17:00, excluding past times and overlaps with confirmed bookings. A patient request starts pending and leaves the slot available to other patients. Repeating the same pending request for a patient and slot is rejected. The secretary can confirm or refuse a pending request, book directly, reschedule, or cancel a confirmed booking.

The scheduling service uses an atomic transaction and an initial SQLite write to serialize the authorization, availability and conflict checks with the mutation. It checks the actor’s current role, active status and session version inside the transaction. A conditional unique constraint protects confirmed bookings with the same date and start time. The service’s overlap check also covers bookings with different starts and overlapping durations. Appointment notes remain private to the doctor and the requesting patient. [Scheduling service](../apps/agenda/services.py) · [Constraints](../apps/agenda/models.py) · [Agenda views](../apps/agenda/views.py)

## Live updates

Two authenticated endpoints use synchronous `StreamingHttpResponse` with one-second polls and five-second heartbeats. Agenda events carry a timestamp and trigger a page refresh for the practice schedule, secretary’s request queue or patient’s appointment list. The patient stream checks ownership. Messaging uses increasing message IDs and batches of up to 100. It checks conversation membership during the poll and again before each message is sent. Hidden tabs close their streams. When visible again, messaging resumes from its last rendered message ID and agenda resumes from the timestamp embedded in the page. The slot-picker page recalculates availability when loaded and the booking service checks it again at submission. [SSE helper](../apps/core/sse.py) · [Agenda stream](../apps/agenda/views.py) · [Messaging stream](../apps/messaging/views.py) · [Browser helper](../static/js/live-events.js)

## Administrative assistant and local RAG

1. The view accepts up to 300 characters and retains the most recent 20 exchanges in the Django session. Medical intent checks run before retrieval or inference. Supported greetings and capability questions get predefined replies. [Chat view](../apps/chatbot/views.py) · [Medical intent checks](../apps/chatbot/safety.py) · [Conversational replies](../apps/chatbot/conversation.py)
2. The retriever normalizes and scores keyword matches against eight predefined documents. It selects passages in the active language and for the signed-in role. Weak or ambiguous evidence can produce an abstention. The documentary bank contains cabinet guidance. The retrieval pipeline does not query patient files or send chat history to Ollama. [Retrieval](../apps/chatbot/retrieval.py) · [Document bank](../apps/chatbot/knowledge.py)
3. With RAG enabled, Django sends the question, language, role and candidate sentences to Ollama’s loopback `/api/chat` endpoint. The adapter forces the local model source and uses a JSON schema to restrict `sentence_refs` to the supplied IDs. The default model is `qwen2.5:1.5b`. [Ollama adapter](../apps/chatbot/generator.py)
4. Django verifies each returned reference, requires coverage of the retrieved passages, rejects unsafe selections and reconstructs the answer from the original sentences. Citations identify the contributing documents. This is extractive RAG. The model selects evidence and Django displays it verbatim. Valid references establish provenance, while relevance still depends on retrieval and sentence selection. [Response validation](../apps/chatbot/generator.py#L192)

FAQ mode uses the matching documents directly. When the runtime is unavailable or times out, the assistant labels the result as documentary fallback. A malformed or unverifiable model reply produces an abstention. The [offline runbook](OFFLINE_DEMO.md) covers installation and switching modes.

## Frontend

The shared [base template](../templates/accounts/base.html) loads local Bootstrap 5.3.3 and Bootstrap Icons 1.11.3. The compiled bundle includes Popper 2.11.8. The files and their MIT notices are in [static/vendor](../static/vendor/). MedConnect’s [`styles/`](../styles/) SCSS sources build to [`static/css/`](../static/css/) with `npm.cmd run build:css`. The templates and browser scripts use Django routes for form submissions and live updates.
