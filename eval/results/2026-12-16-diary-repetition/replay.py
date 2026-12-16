"""저장된 12/13 평가 분석 결과로 일기 글쓰기 단계만 다시 돌린다(사진은 보내지 않음).
사용: python replay.py <server 폴더> <seq-run.json> <결과.json>"""
import json, sys
from datetime import date, timedelta
server, seq_path, out_path = sys.argv[1:4]
sys.path.insert(0, server)
from agent import graph  # noqa: E402
from agent.graph import check_draft, draft_request, stage_history  # noqa: E402
from agent.vision import draft_diary  # noqa: E402
from app.services.kits import build_cultivation_schedule, get_kit  # noqa: E402

rows = json.load(open(seq_path, encoding="utf-8"))
KIT_ID = "vitamin_greens"; KIT = get_kit(KIT_ID); PLANT = KIT["plant_name"]
PLANTED = date(2026, 11, 12); SCHEDULE = build_cultivation_schedule(KIT)
PLANT_ONLY = "기기 안에서 잎이 무성하게 자라 조명 가까이까지 올라와 있어요."

def analysis_of(row, plant_only=False):
    photos = []
    for i, d in enumerate(row["photos"]):
        desc = PLANT_ONLY if plant_only else d
        photos.append({"index": i, "relevant": True, "description": desc,
                       "subject": "plant" if plant_only or "아이" not in desc else "both"})
    a = {"growth_stage": row["ai_stage"], "stage_confidence": row["conf"],
         "activities": ["observe"] if plant_only else row["activities"], "photos": photos}
    if row["trusted"] and row.get("reason"):
        a["stage_reason"] = row["reason"]
    if row.get("change") and not plant_only:
        a["change"] = row["change"]
    return a

def scenario(plan):
    saved, step_done_at, out = [], {}, []
    for name, row, day, plant_only in plan:
        record_date = (PLANTED + timedelta(days=day)).isoformat()
        step = row["saved_step"]
        if day == 0:
            base, prev = "plant", None
        else:
            base, _, prev = stage_history(saved, record_date, PLANTED.isoformat())
        analysis = analysis_of(row, plant_only)
        state = {
            "mode": "roadmap", "record": {"record_date": record_date, "kind": "roadmap", "analysis": analysis},
            "analysis": analysis, "user": {"tone": "parent"},
            "cultivation": {"kit_id": KIT_ID, "plant_name": PLANT, "plant_type": KIT["plant_type"],
                            "planted_at": PLANTED.isoformat(), "current_step": base,
                            "step_done_at": dict(step_done_at), "schedule": SCHEDULE},
            "step": step, "base_step": base, "stage_trusted": row["trusted"], "previous_record_date": prev,
            "recent_diaries": [],
        }
        if hasattr(graph, "recorded_steps"):
            state["recorded_steps"] = graph.recorded_steps(saved, record_date)
        feedback, attempts, text, error = "", 0, None, None
        while True:
            attempts += 1
            req = draft_request({**state, "draft_feedback": feedback})
            cand = draft_diary(**req)
            res = check_draft({**state, "draft_candidate": cand, "draft_attempt": attempts})
            if res.get("draft_valid"):
                text = res["draft_text"]; break
            if res.get("error_code"):
                error = res["error_code"]; break
            feedback = res["draft_feedback"]
        if error is None:
            if step in {"sprout", "leaf", "harvest"} and step not in step_done_at:
                step_done_at[step] = record_date
            saved.append({"record_date": record_date, "step": step})
        item = {"name": name, "day": day + 1, "step": step, "plant_only": plant_only,
                "facts": req["facts"], "attempts": attempts, "draft": text, "error": error}
        out.append(item)
        print(json.dumps(item, ensure_ascii=False), flush=True)
    return out

seq = [(r["name"], r, r["day"], False) for r in rows]
seq += [("13_식물만_잎", rows[9], 34, True), ("14_식물만_수확", rows[11], 41, True)]
# 일주일 간격 기록(타임라인 29일 묶음처럼): 심은 지 7·14·21·28·35일째 → 영양제 날과 겹침
weekly = [(rows[0]["name"], rows[0], 0, False)] + [
    (rows[i]["name"], rows[i], d, False) for i, d in ((1, 7), (3, 14), (5, 21), (7, 28), (9, 35))
]
result = {"seq": scenario(seq), "weekly": scenario(weekly)}
json.dump(result, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
