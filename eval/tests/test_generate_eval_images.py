"""generate_eval_images.py 검증. 가짜 클라이언트로 돈다(Vertex 호출 없음)."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

EVAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVAL))
import generate_eval_images as gi  # noqa: E402

SCENARIO = EVAL / "scenarios" / "phase32_unseen.json"


def png_bytes() -> bytes:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), "green").save(buffer, format="PNG")
    return buffer.getvalue()


class FakeModels:
    def __init__(self, api, behaviour):
        self.api, self.behaviour, self.calls = api, behaviour, []

    def generate_content(self, model, contents, config):
        self.api._request_once()
        self.calls.append({"model": model, "refs": len(contents) - 1, "prompt": contents[-1]})
        mode = self.behaviour.pop(0) if self.behaviour else "ok"
        if mode == "error":
            raise RuntimeError("fake 503")
        usage = SimpleNamespace(prompt_token_count=1500, candidates_token_count=1120, thoughts_token_count=0,
                                candidates_tokens_details=[SimpleNamespace(modality="MediaModality.IMAGE", token_count=1120)])
        if mode == "blocked":
            return SimpleNamespace(candidates=[SimpleNamespace(content=None, finish_reason="IMAGE_SAFETY")], usage_metadata=usage, prompt_feedback=None)
        part = SimpleNamespace(inline_data=SimpleNamespace(data=png_bytes(), mime_type="image/png"))
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]), finish_reason="STOP")],
                               usage_metadata=usage, prompt_feedback=None)


class FakeClient:
    behaviour: list = []
    last = None

    def __init__(self, **kwargs):
        api = SimpleNamespace(_http_options=SimpleNamespace(retry_options=None))
        api._request_once = lambda *a, **k: None
        self._api_client = api
        self.models = FakeModels(api, FakeClient.behaviour)
        FakeClient.last = self


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "device.png").write_bytes(png_bytes())
        (self.dir / "crop.png").write_bytes(png_bytes())
        self.patch = mock.patch("google.genai.Client", FakeClient)
        self.patch.start()
        self.env = mock.patch.dict(os.environ, {"GCP_PROJECT": "fake"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def gen(self, *extra, behaviour=None, max_images="8", cost="1.0"):
        FakeClient.behaviour = list(behaviour or [])
        return gi.main(["generate", "--scenario", str(SCENARIO), "--out-dir", str(self.dir / "out"), "--device-ref", str(self.dir / "device.png"),
                        "--crop-ref", f"vitamin_greens={self.dir / 'crop.png'}", "--max-images", max_images, "--max-cost-usd", cost,
                        "--confirm-paid", *extra])

    def test_pilot_chain_cap_block_regen_and_finalize(self):
        out = self.dir / "out"
        self.assertEqual(self.gen("--only", "N1-01,N1-03,N1-04,N1-06"), 0)
        rows = gi.versions(gi.ledger(out).state())
        self.assertEqual(sorted(rows), ["N1-01", "N1-03", "N1-04", "N1-06"])
        self.assertEqual(rows["N1-04"][0]["refs"], ["device", "crop:vitamin_greens", "anchor:N1-01"])  # 앞 날짜 식물 사진은 넣지 않음
        self.assertEqual(rows["N1-01"][0]["refs"], ["device"])  # 심은 날은 작물 참고 없음
        self.assertAlmostEqual(gi.spent(out), 4 * (1500 * 0.5 + 1120 * 60) / 1e6, places=6)
        # 같은 조건이 아니면 이어 하지 않는다 / --resume 없이도 안 된다
        with self.assertRaises(SystemExit):
            self.gen("--only", "N1-02")
        # 재생성: 사유 필수, 1회만
        with self.assertRaises(SystemExit):
            self.gen("--regenerate", "N1-04", "--resume")
        self.assertEqual(self.gen("--regenerate", "N1-04", "--reason", "ruler must touch the leaves", "--resume"), 0)
        self.assertIn("ruler must touch the leaves", FakeClient.last.models.calls[-1]["prompt"])
        with self.assertRaises(SystemExit):
            self.gen("--regenerate", "N1-04", "--reason", "again", "--resume")
        # 차단: 다시 시도하지 않는다
        self.assertEqual(self.gen("--only", "N1-02", "--resume", behaviour=["blocked"]), 0)
        self.assertEqual(self.gen("--only", "N1-02", "--resume"), 0)
        self.assertEqual(FakeClient.last.models.calls, [])  # 차단 장면은 건너뜀
        # 일시 오류: 멈추고(3) 재개 때 같은 장면 다시
        self.assertEqual(self.gen("--only", "N1-05", "--resume", behaviour=["error"]), 3)
        self.assertEqual(self.gen("--only", "N1-05", "--resume"), 0)  # 4 + 재생성 1 + 차단 1 + 오류 1 + 1 = 8
        # 상한 8 도달 → 새 장면을 시작하지 않음(4), 승인 표시 없이 상한 변경 불가
        self.assertEqual(self.gen("--only", "N1-07", "--resume"), 4)
        with self.assertRaises(SystemExit):
            self.gen("--only", "N1-07", "--resume", max_images="9")
        self.assertEqual(self.gen("--only", "N1-07", "--resume", "--approve-max-calls-change", max_images="9"), 0)
        log = gi.ledger(out)
        self.assertEqual(log.used(), 9)
        self.assertEqual(gi.versions(log.state())["N1-07"][0]["refs"], ["device", "crop:vitamin_greens", "anchor:N1-01", "previous:N1-06"])
        # 선택·최종(전체 장면이 없으면 거부)
        self.assertEqual(gi.main(["select", "--out-dir", str(out), "--choose", "N1-04=2"]), 0)
        with self.assertRaises(SystemExit):
            gi.main(["finalize", "--scenario", str(SCENARIO), "--out-dir", str(out), "--final-dir", str(self.dir / "final")])
        self.assertEqual(gi.main(["sheet", "--scenario", str(SCENARIO), "--out-dir", str(out), "--ids", "N1-01,N1-03,N1-04,N1-06",
                                  "--out", str(self.dir / "sheet.png")]), 0)
        self.assertTrue((self.dir / "sheet.png").exists())
        self.assertEqual(gi.main(["cost", "--out-dir", str(out)]), 0)
        summary = json.loads((out / "cost_summary.json").read_text(encoding="utf-8"))
        self.assertEqual((summary["images"], summary["regenerated"], list(summary["blocked"])), (7, ["N1-04"], ["N1-02"]))

    def test_prompt_change_needs_reason_and_keeps_counts(self):
        out = self.dir / "out"
        self.assertEqual(self.gen("--only", "N1-01"), 0)
        info = out / "generation.json.run.json"
        data = json.loads(info.read_text(encoding="utf-8"))
        data["conditions"]["settings_digest"] = "old"  # 예전 문구로 만든 기록처럼
        info.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.gen("--only", "N1-03", "--resume")  # 사유 없이 바꾸지 않는다
        self.assertEqual(self.gen("--only", "N1-03", "--resume", "--approve-prompt-change", "growth notes"), 0)
        data = json.loads(info.read_text(encoding="utf-8"))
        self.assertEqual(data["condition_history"][0]["reason"], "growth notes")
        self.assertEqual(gi.ledger(out).used(), 2)  # 앞선 호출 수가 이어진다
        data["conditions"]["model"] = "other"  # 고정 조건은 사유가 있어도 이어 하지 않는다
        info.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.gen("--only", "N1-04", "--resume", "--approve-prompt-change", "x")
        prompt = (out / "prompts" / "N1-03_v1.txt").read_text(encoding="utf-8")
        self.assertIn("no reference photo shows today's plants", prompt)
        self.assertIn("first tiny sprouts", prompt)

    def test_cost_cap_and_guards(self):
        self.assertEqual(self.gen("--only", "N1-01,N1-03", cost="0.1"), 4)  # 1장($0.068) 뒤 + 0.07 > 0.1
        with self.assertRaises(SystemExit):
            gi.main(["generate", "--scenario", str(SCENARIO), "--out-dir", str(self.dir / "o2"), "--device-ref", str(self.dir / "device.png"),
                     "--max-images", "3", "--max-cost-usd", "1"])  # --confirm-paid 없음
        with self.assertRaises(SystemExit):
            self.gen("--only", "N1-06R")  # 사진 없는 다시 쓰기 장면


if __name__ == "__main__":
    unittest.main()
