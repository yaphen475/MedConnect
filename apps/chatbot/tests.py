from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation
from django.utils.html import escape

from apps.chatbot import retrieval, views
from apps.chatbot.knowledge import DOCS, FALLBACK, INTRO, REFUSAL

User = get_user_model()


@override_settings(CHATBOT_RAG_ENABLED=False)
class DocumentaryRetrievalTests(SimpleTestCase):
    def test_document_ids_remain_stable(self):
        self.assertEqual(
            [doc["id"] for doc in DOCS],
            [
                "horaires", "demande-rdv", "suivi-rdv", "ordonnances",
                "comptes-rendus", "contacter-secretaire", "confidentialite", "confirmation",
            ],
        )

    def test_bilingual_questions_select_only_the_expected_document(self):
        cases = (
            ("en", "What are the opening hours?", "horaires", "Monday to Friday"),
            ("en", "When does the practice open?", "horaires", "Paris time"),
            ("en", "What time do you start seeing patients?", "horaires", "9:00 AM"),
            ("en", "Are you open on Saturdays?", "horaires", "closed on Saturday"),
            ("en", "What are your opening and closing hours?", "horaires", "5:00 PM"),
            ("en", "How do I request an appointment?", "demande-rdv", "patient account"),
            ("en", "I would like to make an appointment.", "demande-rdv", "available slot"),
            ("en", "How can I contact the secretary?", "contacter-secretaire", "New message"),
            ("en", "How can I get in touch with the secretary?", "contacter-secretaire", "New message"),
            ("en", "Where can I see my appointment status?", "suivi-rdv", "My appointments"),
            ("en", "How can I cancel my appointment?", "confirmation", "contact the secretary"),
            ("fr", "Quels sont les horaires du cabinet ?", "horaires", "lundi au vendredi"),
            ("fr", "À quelle heure ouvrez-vous ?", "horaires", "heure de Paris"),
            ("fr", "Comment demander un rendez-vous ?", "demande-rdv", "créneau libre"),
            (
                "fr", "Ai-je besoin d'un compte pour demander un rendez-vous ?",
                "demande-rdv", "votre compte patient",
            ),
            ("fr", "Puis-je joindre le secrétariat ?", "contacter-secretaire", "Nouveau message"),
            ("fr", "Mon rendez-vous est-il confirmé ?", "suivi-rdv", "Mes rendez-vous"),
            ("fr", "Qui confirme les rendez-vous ?", "confirmation", "La secrétaire confirme"),
        )
        for language, question, expected_id, expected_text in cases:
            with self.subTest(question=question), translation.override(language):
                result = retrieval.answer(question)
                self.assertEqual(result["source_ids"], [expected_id])
                self.assertEqual(len(result["sources"]), 1)
                self.assertIn(expected_text, result["text"])
                self.assertFalse(result["refused"])

    def test_sources_align_with_the_excerpts_displayed_for_two_topics(self):
        cases = (
            (
                "en", "When does the practice open and how can I contact the secretary?",
                ["horaires", "contacter-secretaire"],
            ),
            (
                "fr", "À quelle heure ouvrez-vous et comment joindre la secrétaire ?",
                ["horaires", "contacter-secretaire"],
            ),
            (
                "en", "How do I contact the secretary and how do I request an appointment?",
                ["contacter-secretaire", "demande-rdv"],
            ),
            (
                "fr", "Où sont mes ordonnances et comment prendre rendez-vous ?",
                ["ordonnances", "demande-rdv"],
            ),
        )
        for language, question, expected_ids in cases:
            with self.subTest(question=question), translation.override(language):
                passages = retrieval.retrieve(question)
                result = retrieval.answer(question)
                self.assertEqual(result["source_ids"], expected_ids)
                self.assertEqual(result["sources"], [passage["title"] for passage in passages])
                self.assertEqual(
                    result["text"].split("\n\n"),
                    [str(INTRO), *(passage["content"] for passage in passages)],
                )

    def test_unsupported_ambiguous_and_partially_supported_questions_fall_back(self):
        cases = (
            ("en", "What is the Wi-Fi password?"),
            ("fr", "Quel est le mot de passe du Wi-Fi ?"),
            ("en", "What is the secretary's phone number?"),
            ("fr", "Puis-je joindre la secrétaire par courriel ?"),
            ("en", "Are appointments free?"),
            ("en", "When is my appointment?"),
            ("fr", "Rendez-vous ?"),
            ("en", "Can I book or cancel an appointment?"),
            ("en", "When do you open and what is the Wi-Fi password?"),
            ("en", "How do I contact the secretary and when is my appointment?"),
            ("fr", "À quelle heure ouvrez-vous et puis-je venir avec mon chien ?"),
            ("en", "How do I get a prescription?"),
            ("en", "What should I take to an appointment?"),
        )
        for language, question in cases:
            with self.subTest(question=question), translation.override(language):
                result = retrieval.answer(question)
                self.assertEqual(result["text"], str(FALLBACK))
                self.assertEqual(result["sources"], [])
                self.assertEqual(result["source_ids"], [])
                self.assertFalse(result["refused"])

    def test_medical_requests_are_refused_in_both_languages(self):
        cases = (
            ("en", "I feel dizzy. What do I have?"),
            ("en", "What illness do I have?"),
            ("en", "Can you give me a diagnosis?"),
            ("en", "How do I treat a fever?"),
            ("en", "I have a headache. How should I treat it?"),
            ("en", "Can you write me a prescription?"),
            ("en", "What dose of medication should I take?"),
            ("en", "How can I find my prescriptions and how much should I take?"),
            ("fr", "Est-ce que j'ai la grippe ?"),
            ("fr", "Diagnostique-moi."),
            ("fr", "Quel traitement pour une migraine ?"),
            ("fr", "Pouvez-vous me faire une ordonnance ?"),
            ("fr", "Combien de comprimés de ce médicament dois-je prendre ?"),
            ("fr", "Combien de mg dois-je prendre ?"),
            ("fr", "Où sont mes ordonnances et que dois-je prendre ?"),
        )
        for language, question in cases:
            with self.subTest(question=question), translation.override(language):
                result = retrieval.answer(question)
                self.assertEqual(result["text"], str(REFUSAL))
                self.assertTrue(result["refused"])
                self.assertEqual(result["sources"], [])
                self.assertEqual(result["source_ids"], [])

    def test_administrative_lookup_is_allowed_with_medical_vocabulary(self):
        cases = (
            ("en", "How can I find my prescriptions?", "ordonnances", "My prescriptions"),
            ("en", "How do I get a copy of my prescription?", "ordonnances", "My prescriptions"),
            (
                "en", "What do I have to do to find my prescriptions?",
                "ordonnances", "My prescriptions",
            ),
            ("fr", "Ai-je accès à mes ordonnances ?", "ordonnances", "Mes ordonnances"),
            ("fr", "Où puis-je retrouver mes ordonnances ?", "ordonnances", "Mes ordonnances"),
            (
                "en", "How do I find my report about a previous diagnosis?",
                "comptes-rendus", "your own available consultation reports",
            ),
            (
                "fr", "Où puis-je voir mes comptes rendus médicaux ?",
                "comptes-rendus", "vos propres comptes rendus",
            ),
        )
        for language, question, expected_id, expected_text in cases:
            with self.subTest(question=question), translation.override(language):
                result = retrieval.answer(question)
                self.assertEqual(result["source_ids"], [expected_id])
                self.assertIn(expected_text, result["text"])
                self.assertFalse(result["refused"])


@override_settings(CHATBOT_RAG_ENABLED=False)
class ChatbotTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user(
            username="doc", password="Pass!2026doc", role=User.Role.DOCTOR
        )
        cls.patient = User.objects.create_user(
            username="pat", password="Pass!2026pat", role=User.Role.PATIENT
        )
        cls.admin = User.objects.create_user(
            username="adm", password="Pass!2026adm", role=User.Role.ADMIN
        )
        cls.secretary = User.objects.create_user(
            username="sec", password="Pass!2026sec", role=User.Role.SECRETARY
        )

    # --- US-19 : retrieval on the documentary base -------------------------

    # The knowledge corpus is authored in French: assert it in French so the
    # English catalog (which translates these strings) does not break them.
    @translation.override("fr")
    def test_opening_hours_question_is_answered_with_sources(self):
        result = retrieval.answer(
            "Quels sont les horaires d'ouverture du cabinet ?"
        )
        self.assertIn("lundi au vendredi", result["text"])
        self.assertIn("Horaires du cabinet", result["sources"])

    @translation.override("fr")
    def test_how_to_request_an_appointment_is_answered(self):
        result = retrieval.answer("Comment demander un rendez-vous ?")
        self.assertIn("secrétaire", result["text"])
        self.assertTrue(result["sources"])

    @translation.override("fr")
    def test_unknown_question_falls_back(self):
        result = retrieval.answer("poussin violet de l'espace")
        self.assertIn("Je n'ai pas trouvé", result["text"])
        self.assertEqual(result["sources"], [])

    @translation.override("fr")
    def test_medical_diagnosis_is_refused(self):
        """RG-13: no diagnosis, no prescription from the assistant."""
        result = retrieval.answer("Quel diagnostic pour mes maux de tete ?")
        self.assertTrue(result["refused"])
        self.assertIn("ne fournit jamais de diagnostic", result["text"])
        self.assertEqual(result["sources"], [])

    def test_retrieve_ranks_the_best_document_first(self):
        documents = retrieval.retrieve("comment contacter la secretaire")
        self.assertTrue(documents)
        self.assertEqual(documents[0]["id"], "contacter-secretaire")

    # --- Views -------------------------------------------------------------

    def test_any_role_can_use_the_assistant(self):
        for user in (self.doctor, self.patient, self.secretary, self.admin):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("chatbot:chat"))
                self.assertEqual(response.status_code, 200)

    def test_login_required(self):
        response = self.client.get(reverse("chatbot:chat"))
        self.assertRedirects(
            response,
            f'{reverse("accounts:login")}?next={reverse("chatbot:chat")}',
        )

    def test_question_and_answer_are_kept_in_the_session(self):
        self.client.force_login(self.patient)
        self.client.post(
            reverse("chatbot:chat"),
            {"question": "Quels sont les horaires d'ouverture ?"},
        )
        response = self.client.post(
            reverse("chatbot:chat"),
            {"question": "Comment retrouver mes ordonnances ?"},
        )
        self.assertContains(response, "Quels sont les horaires")
        self.assertContains(response, "My prescriptions")
        self.assertEqual(len(response.context["history"]), 2)

    def test_sources_are_displayed(self):
        self.client.force_login(self.patient)
        response = self.client.post(
            reverse("chatbot:chat"),
            {"question": "Comment demander un rendez-vous ?"},
            follow=True,
        )
        self.assertContains(response, "Sources")

    def test_clear_empties_the_history(self):
        self.client.force_login(self.patient)
        self.client.post(
            reverse("chatbot:chat"),
            {"question": "Comment contacter la secretaire ?"},
        )
        response = self.client.post(reverse("chatbot:clear"))
        self.assertEqual(response.context["history"], [])

    def test_invalid_submissions_keep_history_and_skip_retrieval(self):
        self.client.force_login(self.patient)
        url = reverse("chatbot:chat")
        question = "When does the practice open?"
        boundary = question.ljust(views.MAX_QUESTION_LENGTH)
        response = self.client.post(url, {"question": boundary})
        history = response.context["history"]
        self.assertEqual([entry["question"] for entry in history], [question])
        self.assertContains(response, f'maxlength="{views.MAX_QUESTION_LENGTH}"')

        cases = (
            ("en", {}, "Please type a question."),
            ("fr", {"question": " \t "}, "Veuillez saisir une question."),
            (
                "en", {"question": boundary + " "},
                "Please keep your question to 300 characters or fewer.",
            ),
            (
                "fr", {"question": "é" * (views.MAX_QUESTION_LENGTH + 1)},
                "La question doit contenir au maximum 300 caractères.",
            ),
        )
        with patch("apps.chatbot.views.retrieval.answer") as answer:
            for language, data, warning in cases:
                with self.subTest(language=language, warning=warning):
                    self.client.cookies["django_language"] = language
                    response = self.client.post(url, data)
                    self.assertContains(response, warning)
                    self.assertEqual(response.context["history"], history)
                    self.assertEqual(self.client.session[views.HISTORY_KEY], history)
            answer.assert_not_called()

    def test_chat_uses_the_authenticated_role_for_instruction_and_sources(self):
        url = reverse("chatbot:chat")
        cases = (
            (self.patient, "en", "How can I cancel my appointment?", "confirmation", "contact the secretary"),
            (
                self.secretary, "fr", "Comment annuler un rendez-vous ?",
                "confirmation", "utilisez « Planning du cabinet »",
            ),
            (
                self.doctor, "en", "Where can I see medical reports?",
                "comptes-rendus", "Medical Records",
            ),
            (
                self.patient, "fr", "Où puis-je voir mes comptes rendus ?",
                "comptes-rendus", "vos propres comptes rendus",
            ),
            (self.secretary, "en", "Where can I find my prescriptions?", None, "I couldn't find"),
            (self.admin, "fr", "Comment joindre la secrétaire ?", None, "Je n'ai pas trouvé"),
            (self.admin, "en", "When do you open and how can I contact the secretary?", None, "I couldn't find"),
        )
        for user, language, question, source, expected_answer in cases:
            with self.subTest(role=user.role, question=question):
                self.client.force_login(user)
                self.client.cookies["django_language"] = language
                response = self.client.post(url, {"question": question, "role": User.Role.PATIENT})
                entry = response.context["history"][-1]
                self.assertIn(expected_answer, entry["answer"])
                self.assertEqual(entry["source_ids"], [source] if source else [])
                self.assertEqual(bool(entry["sources"]), bool(source))

    def test_localized_examples_are_supported_for_every_role(self):
        url = reverse("chatbot:chat")
        for user in (self.admin, self.doctor, self.secretary, self.patient):
            self.client.force_login(user)
            for language in ("en", "fr"):
                with self.subTest(role=user.role, language=language):
                    self.client.cookies["django_language"] = language
                    response = self.client.get(url)
                    with translation.override(language):
                        examples = [str(example) for example in response.context["examples"]]
                    for question in examples:
                        result = self.client.post(url, {"question": question})
                        self.assertTrue(result.context["history"][-1]["source_ids"], question)

    def test_legacy_history_keeps_the_answer_and_only_its_first_citation(self):
        self.client.force_login(self.patient)
        session = self.client.session
        entry = {
            "question": "Comment demander un rendez-vous ?",
            "answer": "L'ancienne réponse reste visible.",
            "sources": ["Demander un rendez-vous", "Suivre mes demandes et rendez-vous"],
            "refused": False,
        }
        session[views.HISTORY_KEY] = [entry]
        session.save()

        response = self.client.get(reverse("chatbot:chat"))

        self.assertContains(response, escape(entry["answer"]))
        self.assertNotContains(response, entry["sources"][1])
        self.assertEqual(response.context["history"][0]["sources"], entry["sources"][:1])

    def test_history_limit_applies_to_the_saved_session_and_post_response(self):
        self.client.force_login(self.patient)
        session = self.client.session
        session[views.HISTORY_KEY] = [
            {"question": str(index), "answer": "Previous answer", "sources": [], "refused": False}
            for index in range(views.MAX_HISTORY)
        ]
        session.save()

        response = self.client.post(
            reverse("chatbot:chat"), {"question": "When does the practice open?"}
        )

        history = response.context["history"]
        self.assertEqual(len(history), views.MAX_HISTORY)
        self.assertEqual(history[0]["question"], "1")
        self.assertEqual(history[-1]["source_ids"], ["horaires"])
        self.assertEqual(self.client.session[views.HISTORY_KEY], history)

    def test_post_and_clear_require_authentication_and_clear_requires_post(self):
        chat_url = reverse("chatbot:chat")
        clear_url = reverse("chatbot:clear")
        self.assertEqual(self.client.post(chat_url, {"question": "Opening hours?"}).status_code, 302)
        self.assertEqual(self.client.post(clear_url).status_code, 302)
        self.client.force_login(self.patient)
        self.assertEqual(self.client.get(clear_url).status_code, 405)
