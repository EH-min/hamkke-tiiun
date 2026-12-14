import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agent import cultivation_help_graph as help_agent
from app.models import CultivationHelpRequest
from app.routers import cultivation_help


class CultivationHelpTests(unittest.TestCase):
    def test_explicit_crop_with_particles_or_purpose_overrides_active_kit(self):
        cases = (
            ("바질은 지지대가 필요해요?", "insufficient_evidence"),
            ("바질에도 지지대가 필요해요?", "insufficient_evidence"),
            ("고추만 지지대가 필요해요?", "insufficient_evidence"),
            ("고추용 지지대는 언제 세워요?", "insufficient_evidence"),
            ("방울토마토는 지지대가 필요해요?", "answered"),
            ("방울토마토에도 지지대가 필요해요?", "answered"),
            ("방울토마토만 지지대가 필요해요?", "answered"),
            ("방울토마토용 지지대는 언제 세워요?", "answered"),
        )
        for question, expected in cases:
            for tomato_kit in (False, True):
                with self.subTest(question=question, tomato_kit=tomato_kit):
                    result = help_agent.cultivation_help_graph.invoke({
                        "question": question, "tomato_kit": tomato_kit,
                    })["result"]
                    self.assertEqual(result.status, expected)

    def test_device_scope_checks_requested_device(self):
        cases = (
            ("대형 LG 틔운 물탱크 청소", "insufficient_evidence"),
            ("LG 틔운(대형) 물탱크는 어떻게 세척해요?", "insufficient_evidence"),
            ("큰 LG 틔운 물탱크 청소", "insufficient_evidence"),
            ("틔운 미니 말고 대형 LG 틔운 물탱크 청소", "insufficient_evidence"),
            ("대형 LG 틔운 말고 미니 물탱크 청소 방법", "answered"),
            ("LG 틔운(대형) 말고 틔운 미니 물탱크 세척 방법", "answered"),
            ("큰 틔운이 아니라 틔운 미니 물탱크 청소 방법", "answered"),
            ("대형 틔운 말고 다른 모델 청소 방법", "insufficient_evidence"),
        )
        for question, status in cases:
            with self.subTest(question=question):
                result = help_agent.cultivation_help_graph.invoke({"question": question})
                self.assertEqual(result["result"].status, status)

    def test_crop_names_do_not_span_adjacent_words(self):
        self.assertIsNone(help_agent._other_crops().search("고추만두"))
        self.assertIsNone(help_agent.TOMATO.search("방울토마토만큼"))
        cases = (
            ("방울토마토 지지대에 무엇을 쓰고 추천할 게 있나요?", False, "answered"),
            ("방울 토마토는 지지대를 언제 세워요?", False, "answered"),
            ("고추는 지지대를 언제 세워요?", True, "insufficient_evidence"),
            ("바질 지지대를 세우려고 해요", True, "insufficient_evidence"),
        )
        for question, tomato_kit, status in cases:
            with self.subTest(question=question):
                result = help_agent.cultivation_help_graph.invoke({
                    "question": question, "tomato_kit": tomato_kit,
                })
                self.assertEqual(result["result"].status, status)

    def test_water_level_and_after_washing_phrases(self):
        cases = (
            ("물 높이 보여주는 게 가라앉았어. 뭘 하면 돼?", {"water_refill"}),
            ("물탱크를 씻고 나면 뭘 넣어야 해?", {"tank_cleaning", "weekly_solution"}),
            ("물을 갈 때 어떻게 해?", {"weekly_solution"}),
            ("물을 교체하는 법", {"weekly_solution"}),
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
                {"question": "불이 깜빡일 때 영양제도 넣나요?", "use_model": True}
            )["result"]
        self.assertEqual(result.status, "answered")
        self.assertIn("물만", result.answer)
        self.assertIn("각각 1개", result.answer)
        self.assertEqual(len(result.sources), 2)

    def test_missing_kit_or_wrong_device_does_not_invoke_model(self):
        with patch.object(help_agent, "get_gemini_client") as client:
            for question, tomato_kit in (
                ("지지대는 어떻게 세워요?", False),
                ("대형 틔운의 영양제는요?", True),
                ("큰 틔운 물탱크 청소는 어떻게 해요?", True),
                ("미니가 아닌 틔운 물탱크를 세척하려면요?", True),
                ("바질 지지대와 물 보충 방법", True),
                ("내일 날씨는?", False),
            ):
                result = help_agent.cultivation_help_graph.invoke({
                    "question": question, "tomato_kit": tomato_kit, "use_model": True,
                })["result"]
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertFalse(result.sources)
            client.assert_not_called()

    def test_public_request_preserves_crop_named_like_child_and_skips_gemini(self):
        with (
            patch.object(cultivation_help, "get_firestore_client") as firestore,
            patch.object(help_agent, "get_gemini_client") as client,
        ):
            user_ref = firestore.return_value.collection.return_value.document.return_value
            user_ref.get.return_value.to_dict.return_value = {
                "consent_at": True, "call_name": "고추", "active_cultivation_id": "active",
            }
            cultivation_ref = user_ref.collection.return_value.document.return_value
            cultivation_ref.get.return_value.to_dict.return_value = {
                "status": "active", "kit_id": "cherry_tomato",
            }
            mismatch = cultivation_help.answer_cultivation_help(
                CultivationHelpRequest(question="고추용 지지대는 언제 세워요?"), {"uid": "sample"}
            )
            relevant = cultivation_help.answer_cultivation_help(
                CultivationHelpRequest(question="방울토마토만 지지대가 필요해요?"), {"uid": "sample"}
            )
        self.assertEqual(mismatch.status, "insufficient_evidence")
        self.assertEqual(mismatch.sources, [])
        self.assertEqual(relevant.status, "answered")
        client.assert_not_called()

    def test_official_summary_is_default_even_with_old_name_in_question(self):
        with patch.object(help_agent, "get_gemini_client") as client:
            result = help_agent.cultivation_help_graph.invoke(
                {"question": "이전 별명 Luna와 물 부족 알림을 봤어요"}
            )["result"]
        self.assertEqual(result.status, "answered")
        self.assertNotIn("Luna", result.answer)
        client.assert_not_called()

    def test_citation_must_reference_retrieved_document(self):
        for citation, expected in (("water_refill", "물을 보충해요."), ("unknown", "물만 보충해요.")):
            generated = help_agent._GeneratedAnswer(answer="물을 보충해요.", source_ids=[citation])
            with (
                patch.object(help_agent, "get_gemini_model", return_value="mock"),
                patch.object(help_agent, "get_gemini_client") as client,
            ):
                client.return_value.models.generate_content.return_value = SimpleNamespace(parsed=generated)
                result = help_agent.cultivation_help_graph.invoke(
                    {"question": "물 부족 알림", "use_model": True}
                )["result"]
            self.assertIn(expected, result.answer)
            self.assertEqual(len(result.sources), 1)

    def test_question_is_trimmed_and_length_checked(self):
        self.assertEqual(CultivationHelpRequest(question="  물 부족  ").question, "물 부족")
        for question in ("   ", "a" * 501):
            with self.assertRaises(ValueError):
                CultivationHelpRequest(question=question)
