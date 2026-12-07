from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils.translation import override

from apps.accounts.models import User
from apps.chatbot import retrieval
from apps.chatbot.views import HISTORY_KEY


@override_settings(CHATBOT_RAG_ENABLED=True)
class ConversationTests(SimpleTestCase):
    def test_greetings_receive_a_localized_predefined_reply(self):
        cases = (
            ("fr", "Bonjour", "Bonjour !"),
            ("fr", "SALUT !", "Bonjour !"),
            ("en", "Hello", "Hello!"),
            ("en", "Good morning.", "Hello!"),
        )
        with patch("apps.chatbot.generator.generate") as generate:
            for language, question, greeting in cases:
                with self.subTest(question=question), override(language):
                    result = retrieval.answer(question)
                    self.assertTrue(result["text"].startswith(greeting))
                    self.assertEqual(result["mode"], "predefined")
                    self.assertEqual(result["sources"], [])
                    self.assertEqual(result["source_ids"], [])
        generate.assert_not_called()

    def test_capability_questions_with_and_without_greetings_are_localized(self):
        cases = (
            ("en", "What can you help me with?", "I can explain opening hours", False),
            ("en", "Hi what can you do?", "I can explain opening hours", True),
            ("fr", "Que pouvez-vous faire ?", "Je peux expliquer les horaires", False),
            (
                "fr", "Bonjour, qu'est-ce que vous pouvez faire?",
                "Je peux expliquer les horaires", True,
            ),
        )
        with patch("apps.chatbot.generator.generate") as generate:
            for language, question, description, greeted in cases:
                with self.subTest(question=question), override(language):
                    result = retrieval.answer(question)
                    greeting = "Bonjour !" if language == "fr" else "Hello!"
                    self.assertEqual(result["mode"], "predefined")
                    self.assertEqual(result["sources"], [])
                    self.assertEqual(result["text"].startswith(greeting), greeted)
                    self.assertIn(description, result["text"])
                    example = (
                        "Comment retrouver mes ordonnances ?" if language == "fr"
                        else "How do I find my prescriptions?"
                    )
                    self.assertIn(example, result["text"])
        generate.assert_not_called()

    def test_capabilities_and_examples_fit_the_role(self):
        cases = (
            (User.Role.ADMIN, "fr", "règles de confidentialité", "ordonnances", "secrétaire"),
            (User.Role.DOCTOR, "en", "consultation reports", "your prescriptions", "process appointment requests"),
            (User.Role.SECRETARY, "fr", "traiter les demandes", "ordonnances", "vos comptes rendus"),
            (User.Role.PATIENT, "en", "request and track appointments", "process appointment requests", "privacy rules"),
        )
        with patch("apps.chatbot.generator.generate") as generate:
            for role, language, supported, *restricted in cases:
                question = "Que pouvez-vous faire ?" if language == "fr" else "What can you do?"
                with self.subTest(role=role), override(language):
                    result = retrieval.answer(question, role=role)
                    self.assertEqual(result["mode"], "predefined")
                    self.assertIn(supported, result["text"])
                    for feature in restricted:
                        self.assertNotIn(feature, result["text"])
        generate.assert_not_called()

    def test_greetings_do_not_intercept_documentary_questions(self):
        cases = (
            ("fr", "Bonjour, quels sont les horaires?", "Horaires du cabinet"),
            ("fr", "Salut quels sont les horaires ?", "Horaires du cabinet"),
            ("en", "Hello, when does the practice open?", "Practice opening hours"),
        )
        for language, question, title in cases:
            with self.subTest(question=question), override(language), patch(
                "apps.chatbot.generator.generate", return_value={"sentence_refs": ["horaires:1"]}
            ) as generate:
                result = retrieval.answer(question)
                self.assertEqual(result["mode"], "generated")
                self.assertEqual(result["sources"], [title])
                self.assertEqual(result["source_ids"], ["horaires"])
                generate.assert_called_once()
                self.assertEqual(generate.call_args.kwargs["question"], question)
                self.assertEqual(generate.call_args.kwargs["language"], language)

    def test_medical_requests_take_priority_over_greetings_and_capabilities(self):
        cases = (
            ("fr", "Bonjour, quelle dose dois-je prendre ?"),
            ("fr", "Salut. Que peux-tu faire ? Quel traitement pour une migraine ?"),
            ("en", "Hi. What can you help me with? What dose should I take?"),
            ("en", "Hello what do I have? I feel dizzy."),
        )
        with patch("apps.chatbot.generator.generate") as generate:
            for language, question in cases:
                with self.subTest(question=question), override(language):
                    result = retrieval.answer(question)
                    self.assertTrue(result["refused"])
                    self.assertIsNone(result["mode"])
                    self.assertEqual(result["sources"], [])
        generate.assert_not_called()

    def test_greetings_do_not_intercept_unsupported_requests(self):
        with override("en"), patch("apps.chatbot.generator.generate") as generate:
            result = retrieval.answer("Hello, what is the Wi-Fi password?")
        generate.assert_not_called()
        self.assertIn("couldn't find enough information", result["text"])
        self.assertIsNone(result["mode"])


@override_settings(CHATBOT_RAG_ENABLED=True)
class ConversationViewTests(TestCase):
    def test_predefined_and_generated_labels_are_distinct_in_the_same_history(self):
        user = User.objects.create_user(username="conversation-patient", role=User.Role.PATIENT)
        self.client.force_login(user)
        self.client.cookies["django_language"] = "fr"
        url = reverse("chatbot:chat")
        with patch(
            "apps.chatbot.generator.generate", return_value={"sentence_refs": ["horaires:1"]}
        ) as generate:
            self.client.post(url, {"question": "Bonjour"})
            generate.assert_not_called()
            response = self.client.post(url, {"question": "Bonjour, quels sont les horaires ?"})
            generate.assert_called_once()
        self.assertContains(response, "Réponse prédéfinie")
        self.assertContains(response, "Réponse générée localement")
        self.assertContains(response, 'class="chat-sources mt-2"', count=1)
        entries = self.client.session[HISTORY_KEY]
        self.assertEqual([entry["mode"] for entry in entries], ["predefined", "generated"])
        self.assertEqual([entry["source_ids"] for entry in entries], [[], ["horaires"]])
