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
from app.services import firestore as firestore_service


GUIDE_TEXT = "한 구멍에 여러 싹이 났는지 확인해 보세요."
OBSERVATION = "multiple_seedlings_in_one_hole"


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

    def test_observation_stays_out_of_cached_photo_analysis(self):
        for photo_index, subject, stored in (
            (0, "plant", OBSERVATION),
            (1, "plant", None),
            (0, "child", None),
        ):
            with self.subTest(photo=photo_index, subject=subject):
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
                    "photo_guidance": {"observation": OBSERVATION, "photo_index": photo_index},
                })
                state = {
                    "mode": "full", "record": {"kind": "roadmap"},
                    "template": {"thinning_required": True}, "plant_name": "비타민",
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
                self.assertEqual(result["photo_guide_observation"], stored)
                self.assertNotIn("photo_guide", result["analysis"])
                self.assertNotIn("photo_guidance", result["analysis"])
                self.assertEqual(analyze.call_args.kwargs["guide_kit"], {
                    "thinning_required": True, "support_required": False,
                })


class GuideStorageTests(unittest.TestCase):
    def test_worker_does_not_persist_guidance_in_cached_diary_input(self):
        state = {
            "uid": "user", "record_id": "record", "record_instance_id": "instance", "run": 1,
            "mode": "full", "record": {"kind": "roadmap"}, "step": "sprout", "stage_source": "ai",
            "draft_text": "새싹이 나왔어요.", "analysis": {
                "growth_stage": "sprout", "stage_confidence": 0.9, "photo_guide": GUIDE_TEXT,
            },
            "photo_guide_observation": OBSERVATION,
        }
        with patch.object(graph, "write_if_current", return_value=True) as write:
            graph.save_result(state)
        self.assertNotIn("photo_guide", write.call_args.args[5]["analysis"])
        self.assertEqual(write.call_args.kwargs["photo_guide_observation"], OBSERVATION)

    def test_observation_is_written_only_to_server_private_document(self):
        client = MagicMock()
        transaction = client.transaction.return_value
        public_record = client.collection.return_value.document.return_value.collection.return_value.document.return_value
        public_record.get.return_value.to_dict.return_value = {
            "status": "analyzing", "analysis_run": 1, "record_instance_id": "instance",
            "analysis_mode": "full",
        }
        private_guide = MagicMock()
        with (
            patch.object(firestore_service, "get_firestore_client", return_value=client),
            patch.object(firestore_service.firestore, "transactional", side_effect=lambda call: call),
            patch.object(firestore_service, "photo_guide_ref", return_value=private_guide),
        ):
            self.assertTrue(firestore_service.write_if_current(
                "user", "record", 1, "instance", "full",
                {"status": "draft", "analysis": {"growth_stage": "sprout"}},
                photo_guide_observation=OBSERVATION,
            ))
        self.assertEqual(transaction.update.call_args.args[1]["analysis"], {"growth_stage": "sprout"})
        transaction.set.assert_called_once_with(private_guide, {
            "record_instance_id": "instance", "observation": OBSERVATION,
        })


class PhotoGuideApiTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(cultivations.router)
        app.dependency_overrides[require_user] = lambda: {"uid": "test-user"}
        self.client = TestClient(app)
        database = self.enterContext(patch.object(cultivations, "get_firestore_client"))
        self.enterContext(patch.object(cultivations.firestore, "transactional", side_effect=lambda call: call))
        self.private_guide_ref = self.enterContext(patch.object(cultivations, "photo_guide_ref"))
        self.private_guide = self.private_guide_ref.return_value.get.return_value.to_dict
        self.private_guide.return_value = {"record_instance_id": "instance", "observation": OBSERVATION}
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
        snapshot.id = "record"
        snapshot.to_dict.return_value = {
            "status": "saved", "kind": "roadmap", "step": "sprout", "stage": "sprout",
            "record_instance_id": "instance", **overrides,
        }
        return snapshot

    def test_serves_approved_check_from_latest_saved_record_on_kst_date(self):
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
        for newer in (self.record(step="leaf"), self.record(record_instance_id="new-instance")):
            with self.subTest(record=newer.to_dict.return_value):
                self.records.stream.return_value = [newer, self.record()]
                response = self.client.get("/cultivations/cultivation-1/photo-guide")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"guide": None})

    def test_no_private_lookup_for_draft_or_without_consent(self):
        self.records.stream.return_value = [self.record(status="draft")]
        response = self.client.get("/cultivations/cultivation-1/photo-guide")
        self.assertEqual(response.json(), {"guide": None})
        self.user.get.return_value.to_dict.return_value = {}
        self.assertEqual(self.client.get("/cultivations/cultivation-1/photo-guide").status_code, 403)
        self.private_guide_ref.assert_not_called()

    def test_arbitrary_observation_and_unsupported_kit_are_filtered(self):
        self.records.stream.return_value = [self.record()]
        self.private_guide.return_value["observation"] = "영양제를 넣어 주세요."
        self.assertEqual(self.client.get("/cultivations/cultivation-1/photo-guide").json(), {"guide": None})
        self.private_guide.return_value["observation"] = OBSERVATION
        self.cultivation["kit_id"] = "dill"
        self.assertEqual(self.client.get("/cultivations/cultivation-1/photo-guide").json(), {"guide": None})

    def test_nutrient_day_uses_default_without_reading_records(self):
        self.cultivation["planted_at"] = "2026-12-07"
        response = self.client.get("/cultivations/cultivation-1/photo-guide")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"guide": None})
        self.records.stream.assert_not_called()
        self.private_guide_ref.assert_not_called()
