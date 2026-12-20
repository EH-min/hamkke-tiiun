import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent import album_graph as graph


def chapter(step, child, plant, child_closing="이 장을 오래 간직하고 싶어요."):
    return graph.ChapterText(
        step=step,
        child_sentences=[graph.AlbumSentence(text=child, evidence_ids=[f"{step}-1"])],
        plant_sentences=[graph.AlbumSentence(text=plant, evidence_ids=[f"{step}-1"])],
        child_closing=child_closing,
        plant_closing="이 페이지에 한참 더 머물고 싶어요.",
    )


def response(*chapters):
    return SimpleNamespace(parsed=graph.AlbumText(chapters=list(chapters)))


class AlbumCaptionRetryTests(unittest.TestCase):
    def setUp(self):
        self.state = {
            "uid": "test-user",
            "cultivation_id": "test-cultivation",
            "build_id": "test-build",
            "grouped_records": {
                "plant": [{"record_id": "1", "record_date": "2040-05-01", "activities": ["plant"]}],
                "sprout": [{"record_id": "2", "record_date": "2040-05-04", "activities": ["observe"]}],
            },
        }
        self.generate = Mock()
        album_ref = SimpleNamespace(
            get=lambda: SimpleNamespace(to_dict=lambda: {"status": "building", "build_id": "test-build"})
        )
        self.enterContext(patch.object(
            graph, "get_gemini_client", return_value=SimpleNamespace(
                models=SimpleNamespace(generate_content=self.generate)
            )
        ))
        self.enterContext(patch.object(graph, "get_album_gemini_model", return_value="mock-model"))
        self.enterContext(patch.object(graph, "_album_ref", return_value=album_ref))
        self.enterContext(patch.object(graph, "account_deletion_pending", return_value=False))

    def test_retry_names_missing_evidence_and_keeps_valid_views(self):
        self.generate.side_effect = [
            response(
                chapter("plant", "아이와 씨앗을 심었어요.", "씨앗을 심었어요."),
                chapter("sprout", "싹이 나왔어요.", "아이와 식물을 관찰했어요."),
            ),
            response(chapter("sprout", "식물을 관찰했어요.", "싹이 나왔어요.")),
        ]

        with self.assertLogs(graph.__name__, "WARNING"):
            result = graph.write_chapters(self.state)

        self.assertEqual(self.generate.call_count, 2)
        first, retry = [call.kwargs["contents"] for call in self.generate.call_args_list]
        self.assertIn("step은 기록을 묶는 제목이에요", first)
        retry_context, _ = json.JSONDecoder().raw_decode(retry.split("\n", 1)[1])
        self.assertEqual([entry["step"] for entry in retry_context], ["sprout"])
        self.assertIn("sprout/child_sentences", retry)
        self.assertIn("do not support sprouted", retry)
        self.assertEqual(result["chapters"][0]["child_text"].split("\n")[0], "아이와 씨앗을 심었어요.")
        self.assertEqual(result["chapters"][1]["child_text"].split("\n")[0], "식물을 관찰했어요.")
        self.assertEqual(result["chapters"][1]["plant_text"].split("\n")[0], "아이와 식물을 관찰했어요.")

    def test_retry_ignores_chapters_that_already_passed(self):
        self.generate.side_effect = [
            response(
                chapter("plant", "아이와 씨앗을 심었어요.", "씨앗을 심었어요."),
                chapter("sprout", "싹이 나왔어요.", "아이와 식물을 관찰했어요."),
            ),
            # sprout만 요청했는데 이미 통과한 plant가 다른 문장으로 같이 온다 → plant는 첫 시도 값을 그대로 쓴다.
            response(
                chapter("plant", "아이와 다른 문장을 썼어요.", "이 문장은 쓰이지 않아요."),
                chapter("sprout", "식물을 관찰했어요.", "싹이 나왔어요."),
            ),
        ]

        with self.assertLogs(graph.__name__, "WARNING"):
            result = graph.write_chapters(self.state)

        self.assertEqual(result["chapters"][0]["child_text"].split("\n")[0], "아이와 씨앗을 심었어요.")
        self.assertEqual(result["chapters"][0]["plant_text"].split("\n")[0], "씨앗을 심었어요.")
        self.assertEqual(result["chapters"][1]["child_text"].split("\n")[0], "식물을 관찰했어요.")

    def _retry_with(self, *retry_chapters):
        self.generate.side_effect = [
            response(
                chapter("plant", "아이와 씨앗을 심었어요.", "씨앗을 심었어요."),
                chapter("sprout", "싹이 나왔어요.", "아이와 식물을 관찰했어요."),
            ),
            response(*retry_chapters),
        ]
        with self.assertLogs(graph.__name__, "WARNING"):
            with self.assertRaises(graph.AlbumValidationError) as error:
                graph.write_chapters(self.state)
        return error.exception

    def test_retry_still_rejects_a_missing_requested_chapter(self):
        error = self._retry_with(chapter("plant", "아이와 씨앗을 심었어요.", "씨앗을 심었어요."))
        self.assertEqual(error.code, "CHAPTER_SET_MISMATCH")

    def test_retry_still_rejects_a_duplicate_requested_chapter(self):
        error = self._retry_with(
            chapter("sprout", "식물을 관찰했어요.", "아이와 식물을 관찰했어요."),
            chapter("sprout", "식물을 관찰했어요.", "아이와 식물을 관찰했어요."),
        )
        self.assertEqual(error.code, "CHAPTER_SET_MISMATCH")

    def test_retry_still_rejects_a_step_that_is_not_in_the_album(self):
        error = self._retry_with(
            chapter("sprout", "식물을 관찰했어요.", "아이와 식물을 관찰했어요."),
            chapter("harvest", "식물을 관찰했어요.", "아이와 식물을 관찰했어요."),
        )
        self.assertEqual(error.code, "CHAPTER_SET_MISMATCH")

    def test_unsupported_sprouting_claim_is_replaced_and_never_saved(self):
        self.state["grouped_records"].pop("plant")
        self.generate.return_value = response(
            chapter("sprout", "싹이 나왔어요.", "식물을 관찰했어요.")
        )

        with self.assertLogs(graph.__name__, "WARNING") as logs:
            result = graph.write_chapters(self.state)

        self.assertEqual(self.generate.call_count, 2)
        child, plant = result["chapters"][0]["child_text"], result["chapters"][0]["plant_text"]
        self.assertEqual(child.split("\n")[0], graph.FALLBACK_BODY["child"])
        self.assertEqual(plant.split("\n")[0], "식물을 관찰했어요.")  # 통과한 보기는 그대로
        self.assertNotIn("싹이 나왔", child + plant)
        text = "\n".join(logs.output)
        self.assertIn("FALLBACK_USED", text)
        self.assertIn("original=ACTIVITY_NOT_IN_EVIDENCE", text)

    def test_closing_that_fails_twice_is_replaced_and_the_body_is_kept(self):
        self.state["grouped_records"].pop("plant")
        self.generate.return_value = response(
            chapter("sprout", "식물을 관찰했어요.", "아이와 식물을 관찰했어요.", "관찰한 날이었어요.")
        )

        with self.assertLogs(graph.__name__, "WARNING") as logs:
            result = graph.write_chapters(self.state)

        child, plant = result["chapters"][0]["child_text"], result["chapters"][0]["plant_text"]
        self.assertEqual(child, "식물을 관찰했어요.\n\n" + graph.FALLBACK_CLOSING["child"])
        self.assertEqual(plant.split("\n")[0], "아이와 식물을 관찰했어요.")
        self.assertIn("original=CLOSING_NOT_REFLECTIVE", "\n".join(logs.output))

    def test_retry_for_closing_keeps_valid_body(self):
        self.state["grouped_records"].pop("plant")
        self.generate.side_effect = [
            response(chapter(
                "sprout", "식물을 관찰했어요.", "아이와 식물을 관찰했어요.", "관찰한 날이었어요."
            )),
            response(chapter(
                "sprout", "싹이 나왔어요.", "싹이 나왔어요.", "이 순간을 오래 간직하고 싶어요."
            )),
        ]

        with self.assertLogs(graph.__name__, "WARNING"):
            result = graph.write_chapters(self.state)

        retry = self.generate.call_args.kwargs["contents"]
        self.assertIn("sprout/child_closing", retry)
        self.assertNotIn("sprout/child_sentences:", retry)
        self.assertEqual(
            result["chapters"][0]["child_text"],
            "식물을 관찰했어요.\n\n이 순간을 오래 간직하고 싶어요.",
        )

    def test_structure_errors_still_use_the_job_retry(self):
        self.generate.return_value = SimpleNamespace(parsed=None)
        with self.assertLogs(graph.__name__, "WARNING"):
            with self.assertRaises(graph.AlbumValidationError) as error:
                graph.write_chapters(self.state)
        self.assertEqual(error.exception.code, "STRUCTURED_RESPONSE_MISSING")
        self.assertEqual(self.generate.call_count, 2)

    def test_gemini_failure_still_uses_the_job_retry(self):
        self.generate.side_effect = RuntimeError("model unavailable")
        with self.assertRaises(RuntimeError):
            graph.write_chapters(self.state)

    def test_fallback_texts_pass_the_same_validation(self):
        for view in ("child", "plant"):
            body = graph._render_album_body(
                [graph.AlbumSentence(text=graph.FALLBACK_BODY[view], evidence_ids=["sprout-overview"])],
                {"sprout-overview": {}},
                {},
            )
            self.assertEqual(body, graph.FALLBACK_BODY[view])
            self.assertEqual(graph._render_album_closing(graph.FALLBACK_CLOSING[view]), graph.FALLBACK_CLOSING[view])
        self.assertNotEqual(graph.FALLBACK_BODY["child"], graph.FALLBACK_BODY["plant"])
        self.assertNotEqual(graph.FALLBACK_CLOSING["child"], graph.FALLBACK_CLOSING["plant"])


class AlbumPlantNoteTests(unittest.TestCase):
    """식물 모습·변화 한 줄만 근거로 보내고, 이름·사람·경로가 섞이면 빼며, 일기 본문은 보내지 않는다."""

    USER = {"child_name": "테스트이름", "call_name": "테스트호칭"}

    def notes(self, change_text, **extra):
        return graph._plant_notes({"change": {"kind": "grew", "text": change_text}, **extra}, self.USER)

    def test_plain_plant_lines_are_kept(self):
        self.assertEqual(self.notes("상추 잎이  키트 위로 돋아나 있어요."), {"plant_change": "상추 잎이 키트 위로 돋아나 있어요."})
        record = {"step": "leaf", "stage_source": "ai", "analysis": {"stage_reason": "잎이 키트를 덮고 있어요."}}
        self.assertEqual(graph._plant_notes(record, self.USER), {"plant_look": "잎이 키트를 덮고 있어요."})

    def test_unsafe_lines_are_dropped(self):
        for text in ("테스트호칭이 본 잎이 커졌어요.", "아이가 잎을 만져요.", "엄마가 물을 줬어요.", "{아이} 옆 잎이 자랐어요.", "gs://bucket/a.jpg", ""):
            self.assertEqual(self.notes(text), {}, text)
        self.assertEqual(self.notes("잎이 자랐어요.", kind="free"), {})
        self.assertEqual(graph._plant_notes({"change": None}, self.USER), {})

    def test_prompt_gets_plant_line_but_not_diary_text(self):
        state = {
            "uid": "u", "cultivation_id": "c", "build_id": "b", "user": self.USER,
            "grouped_records": {"leaf": [{
                "record_id": "1", "record_date": "2040-05-10", "activities": ["observe"],
                "change": {"kind": "grew", "text": "잎이 넓게 펼쳐졌어요."},
                "final_text": "테스트호칭이 잎을 보며 웃었어요.",
                "photos": [{"description": "테스트호칭이 잎을 가리켜요."}],
            }]},
        }
        generate = Mock(return_value=response(chapter("leaf", "아이와 함께 잎을 살펴봤어요.", "잎이 넓게 펼쳐졌어요.")))
        with patch.object(graph, "get_gemini_client", return_value=SimpleNamespace(models=SimpleNamespace(generate_content=generate))), \
                patch.object(graph, "get_album_gemini_model", return_value="m"):
            graph.write_chapters(state)
        prompt = generate.call_args.kwargs["contents"]
        self.assertIn("잎이 넓게 펼쳐졌어요.", prompt)
        self.assertNotIn("테스트호칭", prompt)
        self.assertNotIn("웃었어요", prompt)
