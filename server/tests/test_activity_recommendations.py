import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from agent import activity_graph as graph


def idea(activity_type):
    return {
        "activity_type": activity_type,
        "title": "잎 모양 탐험",
        "description": "함께 잎의 모양을 살펴보세요.",
        "child_question": "이 잎은 무엇을 닮았어?",
    }


def response(activity_type):
    return SimpleNamespace(parsed=graph.ActivityIdea(**idea(activity_type)))


def snapshot(values, exists=True):
    return SimpleNamespace(exists=exists, to_dict=lambda: values)


class RepeatedTypeRetryTests(unittest.TestCase):
    def setUp(self):
        self.generate = Mock()
        self.enterContext(patch.object(
            graph, "get_gemini_client", return_value=SimpleNamespace(
                models=SimpleNamespace(generate_content=self.generate)
            )
        ))
        self.enterContext(patch.object(graph, "get_gemini_model", return_value="mock-model"))
        self.state: graph.ActivityState = {
            "plant_name": "청치마상추",
            "stage": "leaf",
            "child_age": "5",
            "record_activities": [],
            "previous_recommendation_types": ["observe", "draw"],
        }

    def test_regenerates_once_when_type_repeats_recent_one(self):
        self.generate.side_effect = [response("observe"), response("talk")]

        with self.assertLogs(graph.__name__, "WARNING"):
            result = graph.generate_activity(self.state)

        self.assertEqual(self.generate.call_count, 2)
        self.assertEqual(result["idea"]["activity_type"], "talk")
        retry_prompt = self.generate.call_args_list[1].kwargs["contents"]
        self.assertIn('["imagine", "talk", "decorate"]', retry_prompt)

    def test_keeps_first_idea_when_retry_returns_nothing(self):
        # 두 번째 응답에 parsed가 없으면(_request_idea가 ValueError) 첫 추천을 버리지 않는다
        self.generate.side_effect = [response("observe"), SimpleNamespace(parsed=None)]

        with self.assertLogs(graph.__name__, "WARNING") as logs:
            result = graph.generate_activity(self.state)

        self.assertEqual(self.generate.call_count, 2)
        self.assertEqual(result["idea"]["activity_type"], "observe")
        self.assertTrue(any("retry failed" in line for line in logs.output))

    def test_keeps_first_idea_when_retry_call_fails(self):
        self.generate.side_effect = [response("draw"), RuntimeError("gemini unavailable")]

        with self.assertLogs(graph.__name__, "WARNING") as logs:
            result = graph.generate_activity(self.state)

        self.assertEqual(result["idea"]["activity_type"], "draw")
        self.assertTrue(any("RuntimeError" in line for line in logs.output))
        self.assertFalse(any("gemini unavailable" in line for line in logs.output))  # 오류 메시지 본문은 로그에 남기지 않는다

    def test_first_request_failure_still_raises(self):
        # 첫 요청이 실패한 경우는 저장할 추천이 없으니 기존처럼 오류로 올린다
        self.generate.side_effect = [SimpleNamespace(parsed=None)]

        with self.assertRaises(ValueError):
            graph.generate_activity(self.state)

    def test_keeps_first_idea_when_type_is_new(self):
        self.generate.side_effect = [response("imagine")]

        result = graph.generate_activity(self.state)

        self.assertEqual(self.generate.call_count, 1)
        self.assertEqual(result["idea"]["activity_type"], "imagine")

    def test_retries_only_once_even_if_repeated_again(self):
        self.generate.side_effect = [response("observe"), response("draw"), response("talk")]

        with self.assertLogs(graph.__name__, "WARNING"):
            result = graph.generate_activity(self.state)

        self.assertEqual(self.generate.call_count, 2)
        self.assertEqual(result["idea"]["activity_type"], "draw")

    def test_first_recommendation_does_not_retry(self):
        self.state["previous_recommendation_types"] = []
        self.generate.side_effect = [response("observe")]

        result = graph.generate_activity(self.state)

        self.assertEqual(self.generate.call_count, 1)
        self.assertEqual(result["idea"]["activity_type"], "observe")


class DeletePendingRecordTests(unittest.TestCase):
    def test_activities_of_records_being_deleted_are_left_out(self):
        today = datetime.now(graph.SEOUL).date().isoformat()
        records = [
            snapshot({"record_date": "2040-05-03", "activities": ["물주기"], "delete_pending": True}),
            snapshot({"record_date": "2040-05-02", "activities": ["관찰하기"]}),
            snapshot({"record_date": "2040-05-01", "activities": ["물주기", "그림 그리기"]}),
        ]
        records_query = MagicMock()
        records_query.where.return_value = records_query
        records_query.stream.return_value = records

        recommendations = MagicMock()
        recommendations.document.return_value = SimpleNamespace(get=lambda: snapshot({}, exists=False))
        recommendations.stream.return_value = []

        user_ref = MagicMock()
        user_ref.get.return_value = snapshot({"consent_at": "2040-01-01", "child_age": "5"})
        user_ref.collection.return_value = records_query
        cultivation_ref = MagicMock()
        cultivation_ref.get.return_value = snapshot(
            {"status": "active", "planted_at": today, "plant_name": "청치마상추", "current_step": "plant"}
        )
        cultivation_ref.collection.return_value = recommendations

        with patch.object(graph, "_refs", return_value=(user_ref, cultivation_ref)):
            result = graph.load_context({"uid": "u", "cultivation_id": "c"})

        self.assertEqual(result["status"], "ready")
        # 삭제 중인 기록의 "물주기"만 있던 활동은 빠지고, 다른 기록의 활동은 그대로 남는다
        self.assertEqual(result["record_activities"], ["관찰하기", "물주기", "그림 그리기"])

    def test_records_without_the_flag_are_all_used(self):
        today = datetime.now(graph.SEOUL).date().isoformat()
        records = [snapshot({"record_date": "2040-05-02", "activities": ["관찰하기"]})]
        records_query = MagicMock()
        records_query.where.return_value = records_query
        records_query.stream.return_value = records
        recommendations = MagicMock()
        recommendations.document.return_value = SimpleNamespace(get=lambda: snapshot({}, exists=False))
        recommendations.stream.return_value = []
        user_ref = MagicMock()
        user_ref.get.return_value = snapshot({"consent_at": "2040-01-01"})
        user_ref.collection.return_value = records_query
        cultivation_ref = MagicMock()
        cultivation_ref.get.return_value = snapshot({"status": "active", "planted_at": today})
        cultivation_ref.collection.return_value = recommendations

        with patch.object(graph, "_refs", return_value=(user_ref, cultivation_ref)):
            result = graph.load_context({"uid": "u", "cultivation_id": "c"})

        self.assertEqual(result["record_activities"], ["관찰하기"])


if __name__ == "__main__":
    unittest.main()
