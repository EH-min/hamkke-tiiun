"""코드 리뷰로 고친 세 상황을 실제 모델(Gemini)로 일기 초안까지 돌려 본다. 시연 12장면에는 없는 상황이다.

A. 수확 단계 보통 날, 식물만 찍은 사진: 팀 생성 이미지(세트 A 수확 단계, 아이 없음)를 1차 분석부터 돌린다.
B. 수확 단계 보통 날, 8일 만의 기록: review2_run{i}의 장면 12 분석을 쓰고 날짜만 8일 뒤로 둔다.
C. 첫 수확 날(장면 11) 일기 [다시 쓰기]: review2_run{i}의 장면 11 분석으로 서비스 load_context와 같은 상태를 만든다.

사용: python review_situations.py <worktree> <out.json>. Firestore·Storage를 쓰지 않는다. 사진 경로·일기를 로그에 남기지 않는다.
"""
import json
import sys
from pathlib import Path

W = Path(sys.argv[1])
sys.path.insert(0, str(W / "server"))
from agent.graph import check_draft, draft_request  # noqa: E402
from agent.vision import draft_diary, sanitize_image, understand_photos  # noqa: E402
from app.services.kits import build_cultivation_schedule, get_kit  # noqa: E402

KIT = get_kit("vitamin_greens")
REPEAT = W / "eval/results/2026-12-16-diary-repetition/repeat"
CULTIVATION = {
    "kit_id": "vitamin_greens", "plant_name": "비타민", "plant_type": KIT["plant_type"], "planted_at": "2026-11-12",
    "current_step": "harvest", "step_done_at": {"plant": "2026-11-12", "sprout": "2026-11-20", "leaf": "2026-11-28", "harvest": "2026-12-19"},
    "schedule": build_cultivation_schedule(KIT),
}


def run_draft(state: dict) -> dict:
    """서비스와 같은 write_draft → check_draft 반복(최대 3회)."""
    feedback, attempt, rejected = "", 0, []
    while True:
        attempt += 1
        request = draft_request({**state, "draft_feedback": feedback})
        candidate = draft_diary(**request)
        result = check_draft({**state, "draft_candidate": candidate, "draft_attempt": attempt})
        if result["draft_valid"] or result.get("error_code") or attempt >= 3:
            break
        feedback = result["draft_feedback"]
        rejected.append(candidate)
    return {"facts": request["facts"], "sent_reason": request["analysis"].get("stage_reason"),
            "recent": request["recent_diaries"], "attempts": attempt, "rejected": rejected,
            "draft": result.get("draft_text"), "error": result.get("error_code")}


def scene(run: int, prefix: str) -> dict:
    rows = json.load(open(REPEAT / f"review2_run{run}.json", encoding="utf-8"))
    return next(row for row in rows if row["name"].startswith(prefix))


def analysis_from(row: dict) -> dict:
    return {"growth_stage": row["ai_stage"], "stage_confidence": row["conf"], "stage_reason": row["stage_reason"],
            "activities": row["activities"], "mood": "",
            "photos": [{"index": k, "relevant": True, "subject": "both", "plant_closeup": False, "description": d,
                        "child_emotion": e or "neutral"} for k, (d, e) in enumerate(zip(row["photos"], row["child_emotions"]))]}


out = []
for run in range(1, 6):
    # A: 식물만 찍은 수확 단계 보통 날 (12/25, 지난 기록 12/22)
    files = [str(W / f"eval/images/gen/setA_A4_{n:02d}.png") for n in (2 * run - 1, 2 * run)]
    photos = [{"index": k, "path": f} for k, f in enumerate(files)]
    images = {k: sanitize_image(open(f, "rb").read(), f) for k, f in enumerate(files)}
    analysis = understand_photos(photos, KIT["plant_name"], images).model_dump(mode="json")
    analysis.pop("change", None)
    analysis["mood"] = ""
    prev12 = scene(run, "12")
    state_a = {"mode": "roadmap", "record": {"record_date": "2026-12-25", "kind": "roadmap"}, "analysis": analysis,
               "user": {"tone": "parent"}, "cultivation": CULTIVATION, "step": "harvest", "base_step": "harvest",
               "stage_trusted": True, "previous_record_date": "2026-12-22",
               "previous_observation": {"record_date": "2026-12-22", "stage_reason": prev12["stage_reason"]},
               "recent_diaries": []}
    a = run_draft(state_a)
    a.update(situation="A", run=run, subjects=[p["subject"] for p in analysis["photos"]],
             descriptions=[p["description"] for p in analysis["photos"]], ai_stage=analysis["growth_stage"])
    out.append(a)

    # B: 장면 12 분석, 8일 만의 수확 단계 기록 (12/30, 지난 기록 12/22)
    row12 = scene(run, "12")
    analysis_b = analysis_from(row12)
    state_b = {**state_a, "record": {"record_date": "2026-12-30", "kind": "roadmap"}, "analysis": analysis_b,
               "previous_record_date": "2026-12-22",
               "previous_observation": {"record_date": "2026-12-22", "stage_reason": row12["stage_reason"]}}
    b = run_draft(state_b)
    b.update(situation="B", run=run)
    out.append(b)

    # C: 첫 수확 날(장면 11) [다시 쓰기]. load_context처럼 stage_gate 결과(base_step 등)와 지난 기록 정보가 없다
    row11 = scene(run, "11")
    # [다시 쓰기]는 저장 전 기록에만 되므로 첫 수확이면 달성일에 수확이 아직 없다(PR #73 리뷰)
    before_save = {**CULTIVATION, "current_step": "leaf",
                   "step_done_at": {k: v for k, v in CULTIVATION["step_done_at"].items() if k != "harvest"}}
    state_c = {"mode": "redraft", "record": {"record_date": row11["record_date"], "kind": "roadmap"},
               "analysis": analysis_from(row11), "user": {"tone": "parent"}, "cultivation": before_save,
               "step": "harvest", "stage_source": "ai", "recent_diaries": []}
    c = run_draft(state_c)
    c.update(situation="C", run=run, original=row11["draft"])
    out.append(c)

    for item in out[-3:]:
        print(item["situation"], run, "시도", item["attempts"], "근거", bool(item["sent_reason"]),
              "| 사실값", sorted(item["facts"]), "\n   ", (item["draft"] or str(item["error"])).replace("\n", " / "),
              "\n    거절:", [c.replace("\n", " / ") for c in item["rejected"]])
json.dump(out, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
