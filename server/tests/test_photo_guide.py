import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent import graph, vision
from agent.vision import GuidedPhotoAnalysis
from app.auth import require_user
from app.routers import cultivations


GUIDE_TEXT = "한 구멍에 여러 싹이 났는지 확인해 보세요."


class PhotoAnalysisGuideTests(unittest.TestCase):
    def test_guidance_prompt_is_included_in_the_existing_photo_request(self):
        with (
            patch.object(vision, "get_gemini_client") as client,
            patch.object(vision, "get_gemini_model", return_value="mock-model"),
        ):
            client.return_value.models.generate_content.return_value = SimpleNamespace(parsed="mock-analysis")
            result = vision.understand_photos(
                [{"index": 0, "path": "test.jpg"}],
                "비타민",
                {0: b"image"},
                guide_kit={"thinning_required": True, "support_required": False},
            )
        self.assertEqual(result, "mock-analysis")
        generate = client.return_value.models.generate_content
        generate.assert_called_once()
        request = generate.call_args.kwargs
        self.assertIs(request["config"].response_schema, GuidedPhotoAnalysis)
        self.assertIn("수경재배 기기", request["contents"][1])
        self.assertIn('"thinning_required": true', request["contents"][1])
        self.assertIn('"support_required": false', request["contents"][1])

    def test_only_short_guidance_with_current_plant_evidence_is_saved(self):
        for text, photo_index, subject, stored in (
            (GUIDE_TEXT, 0, "plant", GUIDE_TEXT),
            (GUIDE_TEXT, 1, "plant", None),
            (GUIDE_TEXT, 0, "child", None),
            ("영양제를 2개 넣으세요.", 0, "plant", None),
            ("정원이와 어느 구멍에 싹이 났는지 확인해 보세요.", 0, "plant", None),
        ):
            with self.subTest(text=text, photo=photo_index, subject=subject):
                analysis = GuidedPhotoAnalysis.model_validate({
                    "relevant_any": True,
                    "growth_stage": "sprout",
                    "stage_confidence": 0.9,
                    "stage_reason": "싹이 올라왔어요",
                    "activities": [],
                    "photos": [{
                        "index": 0, "relevant": True, "subject": subject,
                        "plant_closeup": subject == "plant", "description": "사진",
                    }],
                    "photo_guidance": {"text": text, "photo_index": photo_index},
                })
                state = {
                    "mode": "full", "record": {"kind": "roadmap"},
                    "template": {"thinning_required": True}, "plant_name": "비타민",
                    "user": {"child_name": "정원"},
                    "photos": [{"index": 0, "usable": True}],
                    "image_bytes": {0: b"image"},
                }
                with (
                    patch.object(graph, "_progress", return_value=True),
                    patch.object(graph, "understand_photos", return_value=analysis) as analyze,
                    patch.object(graph.vision, "ImageAnnotatorClient"),
                    patch.object(graph, "detect_emotion", return_value=None),
                ):
                    result = graph.understand_photos_node(state)
                self.assertEqual(result["analysis"].get("photo_guide"), stored)
                self.assertNotIn("photo_guidance", result["analysis"])
                self.assertEqual(analyze.call_args.kwargs["guide_kit"], {
                    "thinning_required": True, "support_required": False,
                })


class PhotoGuideApiTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(cultivations.router)
        app.dependency_overrides[require_user] = lambda: {"uid": "test-user"}
        self.client = TestClient(app)
        database = self.enterContext(patch.object(cultivations, "get_firestore_client"))
        self.user = database.return_value.collection.return_value.document.return_value
        self.user.get.return_value.to_dict.return_value = {"consent_at": True}
        self.cultivation = {
            "status": "active", "kit_id": "vitamin_greens",
            "current_step": "sprout", "planted_at": "2026-12-05",
        }
        self.user.collection.return_value.document.return_value.get.return_value.to_dict.return_value = (
            self.cultivation
        )
        date_mock = self.enterContext(patch.object(cultivations, "datetime"))
        date_mock.now.return_value = datetime(2026, 12, 13, 15, 30, tzinfo=timezone.utc).astimezone(
            cultivations.KST
        )
        collection = self.user.collection.return_value
        collection.where.return_value = collection
        self.records = collection.order_by.return_value.select.return_value

    def record(self, **overrides):
        snapshot = MagicMock()
        snapshot.to_dict.return_value = {
            "status": "saved", "kind": "roadmap", "step": "sprout",
            "analysis": {"photo_guide": GUIDE_TEXT, "growth_stage": "sprout"}, **overrides,
        }
        return snapshot

    def test_serves_only_generated_text_from_latest_saved_record_on_kst_date(self):
        self.records.stream.return_value = [self.record(kind="free"), self.record()]
        response = self.client.get("/cultivations/cultivation-1/photo-guide")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(response.json(), {"guide": {"text": GUIDE_TEXT}})
        filters = [
            (call.kwargs["filter"].field_path, call.kwargs["filter"].value)
            for call in self.user.collection.return_value.where.call_args_list
        ]
        self.assertIn(("record_date", "2026-12-14"), filters)
        self.assertIn(("status", "saved"), filters)

    def test_changed_stage_or_missing_match_does_not_reuse_older_guide(self):
        for newer in (self.record(step="leaf"), self.record(analysis={})):
            with self.subTest(record=newer.to_dict.return_value):
                self.records.stream.return_value = [newer, self.record()]
                response = self.client.get("/cultivations/cultivation-1/photo-guide")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"guide": None})

    def test_nutrient_day_uses_default_without_reading_records(self):
        self.cultivation["planted_at"] = "2026-12-07"
        response = self.client.get("/cultivations/cultivation-1/photo-guide")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"guide": None})
        self.records.stream.assert_not_called()
