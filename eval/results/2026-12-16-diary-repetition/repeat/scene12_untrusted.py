"""시연 장면 12를 '단계를 믿지 못한 날'(근거 없음) 조건으로 다시 써 본다. 예전 5회 실행의 1차 분석 결과를 그대로 쓴다."""
import json, sys
from pathlib import Path
W = Path(sys.argv[1]); sys.path.insert(0, str(W / "server"))
from agent.graph import check_draft, draft_request
from agent.vision import draft_diary
from app.services.kits import build_cultivation_schedule, get_kit
KIT = get_kit("vitamin_greens")
out = []
for i in range(1, 6):
    rows = json.load(open(W / f"eval/results/2026-12-16-diary-repetition/repeat/new_run{i}.json"))
    r = next(x for x in rows if x["name"].startswith("12"))
    analysis = {"growth_stage": r["ai_stage"], "stage_confidence": r["conf"], "activities": r["activities"],
                "photos": [{"index": k, "relevant": True, "subject": "both", "plant_closeup": False, "description": d, "child_emotion": "neutral"}
                           for k, d in enumerate(r["photos"])], "change": r["change"], "mood": ""}
    obs = r["facts"].get("지난 기록 모습")
    observation = {"record_date": "2026-12-15", "stage_reason": obs.split(": ", 1)[1]} if obs else None
    state = {"mode": "roadmap", "record": {"record_date": r["record_date"], "kind": "roadmap", "analysis": analysis},
             "analysis": analysis, "user": {"tone": "parent"},
             "cultivation": {"kit_id": "vitamin_greens", "plant_name": "비타민", "plant_type": KIT["plant_type"], "planted_at": "2026-11-12",
                             "current_step": "harvest", "step_done_at": {"sprout": "2026-11-26", "leaf": "2026-12-04", "harvest": "2026-12-19"},
                             "schedule": build_cultivation_schedule(KIT)},
             "step": "harvest", "base_step": "harvest", "stage_trusted": False, "previous_record_date": "2026-12-19",
             "previous_observation": observation, "recent_diaries": []}
    for rep in range(2):
        feedback, attempt, fbs = "", 0, []
        while True:
            attempt += 1
            req = draft_request({**state, "draft_feedback": feedback})
            cand = draft_diary(**req)
            res = check_draft({**state, "draft_candidate": cand, "draft_attempt": attempt, "user": {}})
            if res["draft_valid"] or res.get("error_code") or attempt >= 3:
                break
            feedback = res["draft_feedback"]; fbs.append(cand)
        out.append({"run": i, "rep": rep, "facts": req["facts"], "attempts": attempt, "rejected": fbs,
                    "draft": res.get("draft_text"), "error": res.get("error_code")})
        print(i, rep, attempt, "|", (res.get("draft_text") or res.get("error_code")).replace("\n", " / "), "| 거절:", [c.replace("\n", " / ") for c in fbs])
json.dump(out, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
