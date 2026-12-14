import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agent import cultivation_help_graph as help_agent
from app.models import CultivationHelpRequest


class CultivationHelpTests(unittest.TestCase):
    def test_water_level_and_after_washing_phrases(self):
        cases = (
            ("물 높이 보여주는 게 가라앉았어. 뭘 하면 돼?", {"water_refill"}),
            ("물탱크를 씻고 나면 뭘 넣어야 해?", {"tank_cleaning", "weekly_solution"}),
        )
        for question, expected in cases:
            with self.subTest(question=question):
                result = help_agent.cultivation_help_graph.invoke(
                    {"question": question, "use_model": False}
                )
                self.assertEqual({guide["id"] for guide in result["guides"]}, expected)
                self.assertEqual(result["result"].status, "answered")

    def test_water_refill_and_weekly_exchange_retrieve_both_sources(self):
        with patch.object(help_agent, "get_gemini_client", side_effect=RuntimeError):
            result = help_agent.cultivation_help_graph.invoke(
                {"question": "불이 깜빡일 때 영양제도 넣나요?"}
            )["result"]
        self.assertEqual(result.status, "answered")
        self.assertIn("물만", result.answer)
        self.assertIn("각각 1개", result.answer)
        self.assertEqual(len(result.sources), 2)

    def test_missing_kit_or_wrong_device_does_not_invoke_model(self):
        with patch.object(help_agent, "get_gemini_client") as client:
            for question in ("지지대는 어떻게 세워요?", "대형 틔운의 영양제는요?", "내일 날씨는?"):
                result = help_agent.cultivation_help_graph.invoke({"question": question})["result"]
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertFalse(result.sources)
            client.assert_not_called()

    def test_citation_must_reference_retrieved_document(self):
        for citation, expected in (("water_refill", "물을 보충해요."), ("unknown", "물만 보충해요.")):
            generated = help_agent._GeneratedAnswer(answer="물을 보충해요.", source_ids=[citation])
            with (
                patch.object(help_agent, "get_gemini_model", return_value="mock"),
                patch.object(help_agent, "get_gemini_client") as client,
            ):
                client.return_value.models.generate_content.return_value = SimpleNamespace(parsed=generated)
                result = help_agent.cultivation_help_graph.invoke({"question": "물 부족 알림"})["result"]
            self.assertIn(expected, result.answer)
            self.assertEqual(len(result.sources), 1)

    def test_question_is_trimmed_and_length_checked(self):
        self.assertEqual(CultivationHelpRequest(question="  물 부족  ").question, "물 부족")
        for question in ("   ", "a" * 501):
            with self.assertRaises(ValueError):
                CultivationHelpRequest(question=question)
