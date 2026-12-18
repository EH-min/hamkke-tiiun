"""Phase 3.2 새 장면 평가용 사진 생성 (유료, Vertex AI Gemini 이미지 모델). research/diary-v2/08-evaluation-readiness.md §14·§15.

기존 평가 도구(memory_eval.py 등)와 분리한 스크립트다. 시나리오 파일은 읽기만 하고 바꾸지 않는다.
장면 문구는 시나리오의 image_style + photo_prompts를 그대로 쓰고, 이 파일의 SETTINGS(재배별 촬영 장소·아이 옷)와
STAGE(작물·단계별 모습)는 같은 재배 안 일관성을 위한 보조 문구다.

하위 명령
  generate  사진 생성. --only로 장면을 고른다. 처음 생성(v1) 또는 --regenerate(v2, 장면당 1회, 사유 필수)
  select    장면별로 쓸 버전을 고른다(기본 v1)
  finalize  고른 사진을 <final-dir>/<기록id>_p0.<ext>로 복사하고 sha256 목록을 쓴다(memory_eval analyze --images)
  sheet     검토용 한 장 이미지(PNG)와 HTML
  cost      시도·사용 토큰·비용 합계

안전장치
- 결과는 저장소 밖에만 쓴다. 콘솔에는 id·개수·비용만 쓴다.
- live 생성은 --confirm-paid, --max-images(시도 상한, 실패·차단 포함), --max-cost-usd가 모두 있어야 한다.
- run_log.py로 시도마다 start → done / error를 남긴다. 이어 할 때 실행 조건(시나리오·모델·해상도·참고 사진)이 다르면 멈추고,
  --max-images는 처음 값과 같아야 한다(바꾸려면 --approve-max-calls-change).
- 차단(이미지 없음·안전 사유)된 장면은 다시 시도하지 않는다. 표시만 하고 사람에게 보고한다(우회 금지).
- 일시 오류(예외)는 멈추고(종료 코드 3), --resume으로 같은 장면을 다시 시도한다. 장면당 시도는 최대 3회.
- SDK 자동 재시도가 켜져 있으면 시작하지 않는다. 시도마다 실제 HTTP 요청 수를 남긴다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_log  # noqa: E402
from replay_heldout import REPO_ROOT, HttpCounter, digest, is_inside  # noqa: E402

PROMPT_VERSION = 3  # 2: 기록별 생장 문구(GROWTH)·앞 사진 식물 복제 금지 안내. 3: 앞 날짜 식물 사진은 같은 식물이 이어져야 하는 장면에만 넣음
# (N1-05가 N1-04 식물을 그대로 복제해 생장 변화가 보이지 않았다. 그 밖의 장면은 기기·장소·인물용 첫 사람 사진만 참고)
PREVIOUS_REF = {"N1-07", "N2-03b", "N3-05", "N4-04", "N4-06"}
MODEL = "gemini-3.1-flash-image"
LOCATION = "global"
IMAGE_SIZE = "1K"
ASPECT = "4:3"
# 2026-12-17 Vertex AI 가격 페이지(Global, Standard): 입력 $0.50/1M, 텍스트 출력 $3.00/1M, 이미지 출력 $60.00/1M(1K = 1,120토큰 ≈ $0.067)
PRICE = {"input": 0.50, "text_output": 3.00, "image_output": 60.00}
EST_PER_IMAGE = 0.07
MAX_ATTEMPTS_PER_SCENE = 3
MAX_VERSIONS = 2  # 처음 1장 + 재생성 1회

DEVICE_RULE = ("The planter MUST be the same white smart indoor garden as in the FIRST reference image: a white rounded-rectangle base, "
               "two square white seed-kit panels on top, each with six round holes, and a white arch-shaped LED light bar over it. "
               "Copy only the planter design from that image, NOT its plants, room or lighting.")
CHILD_RULE = ("If a child appears: keep the child's face out of frame or turned away (show hands, arms, back or side); never a face close-up. "
              "Show exactly the action the scene describes and nothing more (do not add tools, water, or picking that the scene does not mention).")
SETTINGS = {
    "N1": {"place": "a bright Korean apartment dining area; the planter sits on a light oak dining table by a window with sheer white curtains, soft morning daylight",
           "child": "a small child wearing a mustard-yellow long-sleeve shirt"},
    "N2": {"place": "a child's room; the planter sits on a white study desk against a pale mint wall, daylight from the left",
           "child": "a child wearing a navy hooded sweatshirt"},
    "N3": {"place": "a kitchen; the planter sits on a light grey stone counter next to a small potted herb, warm daylight",
           "child": "a child wearing a light blue knit sweater"},
    "N4": {"place": "a living room; the planter sits on a low walnut sideboard in front of a beige wall, daylight from a window on the right",
           "child": "a child wearing a red-and-white striped long-sleeve shirt"},
}
CROP = {
    "vitamin_greens": "vitamin greens (Korean bitamin-chae, a tatsoi-like leafy green): dark glossy green, rounded spoon-shaped leaves on pale green stems",
    "perilla": "Korean perilla (kkaennip): broad round-to-heart-shaped serrated green leaves",
    "snapdragon_pink": "pink snapdragon: upright stems with narrow lance-shaped leaves; pink flowers on a spike when blooming",
    "cherry_tomato": "cherry tomato: tomato seedlings with lobed compound leaves; small round fruits in clusters when fruiting",
}
# 기록별 생장 모습(시간이 지나며 눈에 띄게 달라지도록). 장면 문구(photo_prompts)와 어긋나지 않게 크기·잎 수·밀도만 정한다
GROWTH = {
    "N1-01": "seed kit just installed: every hole shows a bare seed cap, no plants at all",
    "N1-02": "3 days after planting, still waiting for germination: every hole shows a bare seed cap, no sprouts",
    "N1-03": "first tiny sprouts about 1 cm tall with two small oval seed leaves, in several holes; other holes still bare; the kit top is fully visible",
    "N1-04": "young plants about 5-6 cm tall, each with 3-4 small spoon-shaped true leaves; plenty of the white kit top is still visible",
    "N1-05": "clearly bigger and fuller than a week earlier: plants about 9-11 cm tall, 6-8 leaves each, neighbouring leaves begin to overlap and hide part of the kit top",
    "N1-06": "fully grown and bushy, ready to harvest: plants about 15-18 cm tall, dense rosettes of many glossy dark-green spoon-shaped leaves that cover most of the white kit top",
    "N1-07": "3 days after the first harvest: still bushy plants, with a few gaps where leaves were picked",
    "N2-00": "3 days after planting: every hole shows a bare seed cap, no sprouts",
    "N2-01": "first perilla sprouts about 1 cm tall with two round seed leaves, in several holes; the kit top is fully visible",
    "N2-02": "young perilla about 5 cm tall with 2-3 pairs of small serrated true leaves; much of the kit top still visible",
    "N2-03": "clearly larger perilla about 10-12 cm tall with several pairs of broad serrated leaves that start to overlap",
    "N2-03b": "the SAME day as the previous photo: exactly the same plant size and leaf count as that photo, only the light is different (evening)",
    "N3-01": "seed kit just installed: every hole shows a bare seed cap, no plants at all",
    "N3-02": "tiny snapdragon sprouts about 0.5-1 cm tall with two thin seed leaves, in several holes",
    "N3-03": "small snapdragon seedlings about 3-4 cm tall with a few narrow leaves",
    "N3-04": "taller snapdragon plants about 15 cm tall with narrow leaves and short spikes of closed pink buds; no open flower anywhere",
    "N3-05": "a week later the same snapdragons, slightly taller; the first few pink snapdragon flowers are open at the bottom of the spikes, other buds still closed",
    "N4-01": "seed kit just installed: every hole shows a bare seed cap, no plants at all",
    "N4-02": "cherry tomato sprouts about 1-2 cm tall with two narrow seed leaves",
    "N4-03": "tomato seedlings about 6-8 cm tall with several lobed true leaves",
    "N4-04": "a week later, slightly bigger seedlings about 10 cm tall; overall it looks similar to last week",
    "N4-05": "bushy cherry tomato plants about 25-30 cm tall with clusters of small green unripe tomatoes; none are red and none are picked",
    "N4-06": "2 days later: the same bushy plants with small green unripe tomatoes, none picked",
}
STAGE = {
    "plant": "freshly planted: every hole shows a bare seed cap, no plants at all",
    "wait": "no sprouts yet: every hole still shows a bare seed cap",
    "sprout": "tiny new sprouts about 1 cm tall with two small seed leaves, in some holes; other holes still bare",
    "leaf": "young plants with several true leaves, clearly bigger than sprouts but not yet bushy",
    "harvest": "mature plants at harvest size (for flowers: buds or flowers as the scene says; for tomatoes: fruits as the scene says)",
}


def now_kst() -> str:
    return dt.datetime.now(run_log.KST).isoformat(timespec="seconds")


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def records(scenario: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(s, r) for s in scenario["sets"] for r in s["records"] if not r.get("redraft_of")]


def private(path: Path) -> Path:
    if is_inside(path, REPO_ROOT):
        sys.exit("사진·기록은 저장소 밖 비공개 폴더에 두세요.")
    return path


def ledger(out_dir: Path) -> run_log.RunLog:
    info = out_dir / "generation.json.run.json"
    if not info.exists():
        sys.exit("생성 기록이 없어요.")
    return run_log.RunLog(out_dir / "generation.json", load(info), 1)


def versions(state: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for row in state["done"].values():
        found.setdefault(row["id"], []).append(row)
    return {rid: sorted(rows, key=lambda r: r["version"]) for rid, rows in found.items()}


def attempts_and_blocks(log: run_log.RunLog) -> tuple[dict[str, int], dict[str, str]]:
    attempts: dict[str, int] = {}
    blocked: dict[str, str] = {}
    for event in log.events:
        rid = event["key"].split("#")[0]
        if event["event"] == "start":
            attempts[rid] = attempts.get(rid, 0) + 1
        if event["event"] == "error" and str(event.get("exception", "")).startswith("BLOCKED"):
            blocked[rid] = event["exception"]
    return attempts, blocked


def spent(out_dir: Path) -> float:
    path = out_dir / "costs.jsonl"
    if not path.exists():
        return 0.0
    return round(sum(json.loads(line)["cost_usd"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()), 6)


def usage_cost(usage: Any) -> dict[str, Any]:
    if usage is None:
        return {"input_tokens": None, "image_output_tokens": None, "text_output_tokens": None, "cost_usd": EST_PER_IMAGE, "estimated": True}
    image_out = sum(d.token_count or 0 for d in (usage.candidates_tokens_details or []) if str(d.modality).endswith("IMAGE"))
    total_out = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
    text_out = max(total_out - image_out, 0)
    input_tokens = usage.prompt_token_count or 0
    cost = input_tokens * PRICE["input"] / 1e6 + image_out * PRICE["image_output"] / 1e6 + text_out * PRICE["text_output"] / 1e6
    return {"input_tokens": input_tokens, "image_output_tokens": image_out, "text_output_tokens": text_out, "cost_usd": round(cost, 6), "estimated": False}


def mime_of(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


def selected_file(out_dir: Path, rid: str, rows: list[dict[str, Any]]) -> Path:
    choice = (load(out_dir / "selection.json") if (out_dir / "selection.json").exists() else {}).get(rid, {}).get("version", 1)
    row = next((r for r in rows if r["version"] == choice), rows[0])
    return out_dir / "raw" / row["file"]


PROMPT_KEYS = ("prompt_version", "settings_digest", "crop_refs_sha256")  # 사람 검토 뒤 바꿀 수 있는 조건(모델·시나리오·기기 참고·해상도는 고정)


def approve_prompt_change(out_dir: Path, conditions: dict[str, Any], reason: str | None) -> None:
    """프롬프트 보조 문구·작물 참고 사진을 바꿨을 때, 사유를 남기고 기록된 조건을 갱신한다. 호출 수·비용 기록은 그대로 이어진다."""
    path = out_dir / "generation.json.run.json"
    if not path.exists():
        return
    info = load(path)
    old = info.get("conditions") or {}
    changed = [k for k in PROMPT_KEYS if old.get(k) != conditions.get(k)]
    locked = [k for k in set(old) | set(conditions) if k not in PROMPT_KEYS and old.get(k) != conditions.get(k)]
    if not changed or locked:
        return  # 바뀐 게 없거나 고정 조건이 바뀜(run_log가 거부)
    if not reason:
        sys.exit(f"프롬프트 조건이 바뀌었어요({', '.join(changed)}). 사람 검토 뒤 --approve-prompt-change '사유'를 주세요.")
    info.setdefault("condition_history", []).append({"changed": {k: [old.get(k), conditions.get(k)] for k in changed}, "reason": reason, "at": now_kst()})
    info["conditions"] = {**old, **{k: conditions[k] for k in changed}}
    path.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")


def build_prompt(scenario: dict[str, Any], scene_set: dict[str, Any], record: dict[str, Any], notes: list[str]) -> str:
    setting = SETTINGS[scene_set["id"]]
    step = record.get("expected_step") or "plant"
    days = (dt.date.fromisoformat(record["record_date"]) - dt.date.fromisoformat(scene_set["planted_at"])).days
    lines = [
        scenario["image_style"],
        DEVICE_RULE,
        f"Setting (identical in every photo of this cultivation): {setting['place']}.",
        f"Person (only if the scene mentions a child): {setting['child']}. {CHILD_RULE}",
        f"Crop in the seed kit: {CROP[scene_set['kit_id']]}.",
        f"Growth on day {days} after planting: {GROWTH.get(record['id'], STAGE[step])}. If the scene text below is more specific, follow the scene text.",
        *notes,
        f"Scene: {record['photo_prompts'][0]}",
        "Photo format: 4:3 landscape, casual handheld framing. No text, no logos, no watermark.",
    ]
    return "\n".join(lines)


def cmd_generate(args: argparse.Namespace) -> int:
    from google import genai  # noqa: PLC0415
    from google.genai import types  # noqa: PLC0415

    out_dir = private(args.out_dir)
    scenario = load(args.scenario)
    wanted = args.only.split(",") if args.only else [r["id"] for _s, r in records(scenario)]
    if args.regenerate and (not args.reason or args.only):
        sys.exit("--regenerate 는 --reason(재생성 사유)과 함께, --only 없이 써요.")
    if not args.confirm_paid or not args.max_images or args.max_cost_usd is None:
        sys.exit("유료 생성은 --confirm-paid, --max-images, --max-cost-usd 가 모두 필요해요.")
    project = os.getenv("GCP_PROJECT", "").strip()
    if not project:
        sys.exit("GCP_PROJECT 가 필요해요.")
    refs = {"device": args.device_ref.read_bytes()}
    crop_refs, crop_mimes = {}, {}
    for item in args.crop_ref or []:
        kit, path = item.split("=", 1)
        crop_refs[kit], crop_mimes[kit] = Path(path).read_bytes(), mime_of(Path(path))
    conditions = {"command": "generate_eval_images", "prompt_version": PROMPT_VERSION, "scenario_digest": digest(scenario),
                  "model": MODEL, "location": LOCATION, "image_size": IMAGE_SIZE, "aspect": ASPECT,
                  "device_ref_sha256": hashlib.sha256(refs["device"]).hexdigest(),
                  "crop_refs_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(crop_refs.items())},
                  "settings_digest": digest([SETTINGS, CROP, STAGE, GROWTH, DEVICE_RULE, CHILD_RULE, sorted(PREVIOUS_REF)])}
    out_dir.mkdir(parents=True, exist_ok=True)
    approve_prompt_change(out_dir, conditions, args.approve_prompt_change)
    log = run_log.RunLog.open(out_dir / "generation.json", conditions, args.max_images, args.resume, args.approve_max_calls_change, reserve=1)
    client = genai.Client(vertexai=True, project=project, location=LOCATION)
    counter = HttpCounter(client)
    run_log.check_sdk_retry(counter)
    by_id = {r["id"]: (s, r) for s, r in records(scenario)}
    targets = [args.regenerate] if args.regenerate else wanted
    for rid in targets:
        if rid not in by_id:
            sys.exit(f"사진을 만드는 기록이 아니에요: {rid}")
    order = [r["id"] for _s, r in records(scenario)]
    for rid in sorted(targets, key=order.index):
        scene_set, record = by_id[rid]
        state = log.state()
        have = versions(state)
        attempts, blocked = attempts_and_blocks(log)
        if rid in blocked:
            print(f"{rid}: 차단된 장면이라 다시 시도하지 않아요({blocked[rid]}). 보고 대상.", file=sys.stderr)
            continue
        existing = have.get(rid, [])
        if args.regenerate:
            if len(existing) != 1:
                sys.exit(f"{rid}: 재생성은 처음 사진이 1장 있을 때 1회만 할 수 있어요(현재 {len(existing)}장).")
        elif existing:
            continue
        if attempts.get(rid, 0) >= MAX_ATTEMPTS_PER_SCENE:
            sys.exit(f"{rid}: 장면당 시도 {MAX_ATTEMPTS_PER_SCENE}회를 다 썼어요. 사람이 판단해야 해요.")
        if not log.can_start():
            log.stop("stopped_max_images")
            print(f"사진 시도 상한 {log.info['max_calls']}: 사용 {log.used()}회. 멈춤.", file=sys.stderr)
            return 4
        if spent(out_dir) + EST_PER_IMAGE > args.max_cost_usd:
            log.stop("stopped_max_cost")
            print(f"비용 상한 ${args.max_cost_usd}: 사용 ${spent(out_dir):.3f}. 멈춤.", file=sys.stderr)
            return 4
        # 참고 사진: 기기, (싹 이후) 작물, 같은 재배의 바로 앞 사진(생장 연속), 같은 재배에서 처음 사람이 나온 사진(같은 아이·장소)
        parts = [types.Part.from_bytes(data=refs["device"], mime_type=mime_of(args.device_ref))]
        ref_names = ["device"]
        notes = []
        step = record.get("expected_step") or "plant"
        if step not in {"plant", "wait"} and scene_set["kit_id"] in crop_refs:
            parts.append(types.Part.from_bytes(data=crop_refs[scene_set["kit_id"]], mime_type=crop_mimes[scene_set["kit_id"]]))
            ref_names.append(f"crop:{scene_set['kit_id']}")
            notes.append(f"Reference image {len(parts)} shows what this crop looks like when grown; draw it at the size for today's growth stage, not bigger.")
        earlier = [r["id"] for _s, r in records(scenario) if _s["id"] == scene_set["id"] and order.index(r["id"]) < order.index(rid) and r["id"] in have]
        anchor = next((e for e in earlier if "no people" not in by_id[e][1]["photo_prompts"][0].lower()), None)
        if not (rid in PREVIOUS_REF and earlier):
            notes.append("Draw the plants only from the growth note and crop description below; no reference photo shows today's plants.")
        if anchor:
            path = selected_file(out_dir, anchor, have[anchor])
            parts.append(types.Part.from_bytes(data=path.read_bytes(), mime_type=mime_of(path)))
            ref_names.append(f"anchor:{anchor}")
            notes.append(f"Reference image {len(parts)} is an earlier photo from the same home: keep the same room, table, lighting and the same child's clothes. "
                         "Do NOT copy its plants.")
        use_previous = rid in PREVIOUS_REF and earlier
        if use_previous and earlier[-1] != anchor:
            path = selected_file(out_dir, earlier[-1], have[earlier[-1]])
            parts.append(types.Part.from_bytes(data=path.read_bytes(), mime_type=mime_of(path)))
            ref_names.append(f"previous:{earlier[-1]}")
        if use_previous:
            notes.append(f"The last reference image is the same plants on {by_id[earlier[-1]][1]['record_date']}. Keep the same plants (variety and "
                         "arrangement in the holes) and change them only as the growth note for today says.")
        if args.regenerate:
            notes.append(f"Correction for this retake: {args.reason}")
        prompt = build_prompt(scenario, scene_set, record, notes)
        version = len(existing) + 1
        key = f"{rid}#v{version}"
        log.start(key)
        http_before = counter.count
        try:
            response = client.models.generate_content(
                model=MODEL, contents=[*parts, prompt],
                config=types.GenerateContentConfig(response_modalities=["IMAGE"],
                                                   image_config=types.ImageConfig(aspect_ratio=ASPECT, image_size=IMAGE_SIZE)))
        except Exception as exc:  # noqa: BLE001  일시 오류: 기록하고 멈춘다(비용은 추정치로 남김)
            http = counter.count - http_before
            code = getattr(exc, "code", None)
            name = type(exc).__name__ + (f":{code}" if code is not None else "")
            blocked_like = code == 400 and "safety" in str(exc).lower()
            log.error(key, ("BLOCKED:" if blocked_like else "") + name, 1, http)
            with (out_dir / "costs.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps({"key": key, "at": now_kst(), "result": "error", "cost_usd": 0.0, "note": name}) + "\n")
            log.stop("stopped_exception")
            print(f"{rid}: 예외 {name}. 멈춤.", file=sys.stderr)
            return 3
        http = counter.count - http_before
        cost = usage_cost(getattr(response, "usage_metadata", None))
        candidate = (response.candidates or [None])[0]
        image = None
        if candidate is not None and candidate.content and candidate.content.parts:
            image = next((p.inline_data for p in candidate.content.parts if getattr(p, "inline_data", None)), None)
        finish = str(getattr(candidate, "finish_reason", None)) if candidate is not None else str(getattr(response.prompt_feedback, "block_reason", None))
        with (out_dir / "costs.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps({"key": key, "at": now_kst(), "result": "image" if image else "no_image", "finish": finish, **cost}) + "\n")
        if image is None:
            log.error(key, f"BLOCKED:{finish}", 1, http)
            log.stop("stopped_blocked")
            print(f"{rid}: 이미지가 오지 않았어요({finish}). 우회하지 않고 보고 대상으로 남김.", file=sys.stderr)
            continue
        ext = ".png" if "png" in (image.mime_type or "") else ".jpg"
        name = f"{rid}_v{version}{ext}"
        (out_dir / "raw").mkdir(parents=True, exist_ok=True)
        (out_dir / "raw" / name).write_bytes(image.data)
        (out_dir / "prompts").mkdir(parents=True, exist_ok=True)
        (out_dir / "prompts" / f"{rid}_v{version}.txt").write_text(prompt + "\n\nrefs: " + ", ".join(ref_names) + "\n", encoding="utf-8")
        row = {"id": rid, "version": version, "file": name, "sha256": hashlib.sha256(image.data).hexdigest(), "mime": image.mime_type,
               "prompt_version": PROMPT_VERSION, "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
               "finish": finish, "refs": ref_names, "reason": args.reason if args.regenerate else None, "at": now_kst(), **cost}
        log.done(key, row, 1, http)
        hidden = run_log.check_http(1, http)
        if hidden:
            log.stop("stopped_hidden_retry")
            print(f"{rid}: {hidden}. 멈춤.", file=sys.stderr)
            return 3
        print(f"{rid} v{version}: 생성 · ${cost['cost_usd']:.4f}", file=sys.stderr)
    log.stop("paused")
    state = log.state()
    print(f"시도 {log.used()}/{log.info['max_calls']}회, 비용 합계 ${spent(out_dir):.4f}/{args.max_cost_usd}", file=sys.stderr)
    return 0


def cmd_select(args: argparse.Namespace) -> int:
    out_dir = private(args.out_dir)
    have = versions(ledger(out_dir).state())
    path = out_dir / "selection.json"
    selection = load(path) if path.exists() else {}
    for item in args.choose:
        rid, version = item.split("=")
        if not any(r["version"] == int(version) for r in have.get(rid, [])):
            sys.exit(f"{rid} v{version} 사진이 없어요.")
        selection[rid] = {"version": int(version), "note": args.note, "at": now_kst()}
    path.write_text(json.dumps(selection, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    out_dir, final = private(args.out_dir), private(args.final_dir)
    scenario = load(args.scenario)
    have = versions(ledger(out_dir).state())
    missing = [r["id"] for _s, r in records(scenario) if r["id"] not in have]
    if missing:
        sys.exit(f"사진이 없는 장면: {missing}")
    if final.exists() and any(final.iterdir()):
        sys.exit("최종 폴더가 비어 있지 않아요.")
    final.mkdir(parents=True, exist_ok=True)
    listing = {}
    for _s, record in records(scenario):
        source = selected_file(out_dir, record["id"], have[record["id"]])
        target = final / f"{record['id']}_p0{source.suffix}"
        shutil.copyfile(source, target)
        listing[target.name] = {"from": source.name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
    (out_dir / "final_manifest.json").write_text(json.dumps(listing, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"최종 사진 {len(listing)}장 → {final}", file=sys.stderr)
    return 0


def cmd_sheet(args: argparse.Namespace) -> int:
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    out_dir = private(args.out_dir)
    scenario = load(args.scenario)
    have = versions(ledger(out_dir).state())
    by_id = {r["id"]: (s, r) for s, r in records(scenario)}
    ids = args.ids.split(",")
    tiles = []
    for rid in ids:
        for row in have.get(rid, []):
            if args.all_versions or row["file"] == selected_file(out_dir, rid, have[rid]).name:
                tiles.append((rid, row))
    if not tiles:
        sys.exit("보여 줄 사진이 없어요.")
    width, cols = 640, args.cols
    font = ImageFont.truetype("/System/Library/Fonts/AppleSDGothicNeo.ttc", 22)
    small = ImageFont.truetype("/System/Library/Fonts/AppleSDGothicNeo.ttc", 17)
    cells = []
    for rid, row in tiles:
        image = Image.open(out_dir / "raw" / row["file"]).convert("RGB")
        image = image.resize((width, int(image.height * width / image.width)))
        _s, record = by_id[rid]
        cell = Image.new("RGB", (width, image.height + 90), "white")
        cell.paste(image, (0, 90))
        draw = ImageDraw.Draw(cell)
        draw.text((10, 8), f"{rid} v{row['version']} · {record['record_date']} · {record.get('expected_step')}", fill="black", font=font)
        draw.text((10, 40), (record.get("purpose") or "")[:44], fill="#444", font=small)
        draw.text((10, 62), record["photo_prompts"][0][:80], fill="#666", font=small)
        cells.append(cell)
    rows = (len(cells) + cols - 1) // cols
    height = max(c.height for c in cells)
    sheet = Image.new("RGB", (width * cols + 10 * (cols - 1), height * rows + 10 * (rows - 1)), "#ddd")
    for index, cell in enumerate(cells):
        sheet.paste(cell, ((index % cols) * (width + 10), (index // cols) * (height + 10)))
    target = private(args.out)
    sheet.save(target)
    page = "".join(f"<figure><img src='raw/{html.escape(row['file'])}' width=480><figcaption>{html.escape(rid)} v{row['version']}</figcaption></figure>"
                   for rid, row in tiles)
    target.with_suffix(".html").write_text(f"<!doctype html><meta charset=utf-8><body style='display:flex;flex-wrap:wrap'>{page}</body>", encoding="utf-8")
    print(f"검토용 {len(cells)}장 → {target}", file=sys.stderr)
    return 0


def cmd_cost(args: argparse.Namespace) -> int:
    out_dir = private(args.out_dir)
    log = ledger(out_dir)
    attempts, blocked = attempts_and_blocks(log)
    have = versions(log.state())
    rows = [json.loads(line) for line in (out_dir / "costs.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    summary = {"attempts": log.used(), "max_images": log.info.get("max_calls"), "images": sum(len(v) for v in have.values()),
               "scenes_with_image": len(have), "regenerated": sorted(rid for rid, v in have.items() if len(v) > 1),
               "blocked": blocked, "http_requests": log.state()["http"], "cost_usd": spent(out_dir),
               "estimated_rows": sum(1 for r in rows if r.get("estimated")),
               "tokens": {k: sum(r.get(k) or 0 for r in rows) for k in ("input_tokens", "image_output_tokens", "text_output_tokens")}}
    (out_dir / "cost_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False), file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 3.2 평가용 사진 생성(유료)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("generate")
    p.add_argument("--scenario", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--device-ref", type=Path, required=True)
    p.add_argument("--crop-ref", action="append", help="kit_id=사진 경로")
    p.add_argument("--only", help="쉼표로 나열한 기록 id")
    p.add_argument("--regenerate", help="재생성할 기록 id(장면당 1회)")
    p.add_argument("--reason", help="재생성 사유(프롬프트에 교정 문구로 붙는다)")
    p.add_argument("--max-images", type=int)
    p.add_argument("--max-cost-usd", type=float)
    p.add_argument("--confirm-paid", action="store_true")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--approve-max-calls-change", action="store_true")
    p.add_argument("--approve-prompt-change", help="프롬프트 보조 문구·작물 참고 사진 변경 사유(사람 검토 뒤)")
    p.set_defaults(func=cmd_generate)
    p = sub.add_parser("select")
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--choose", nargs="+", required=True, help="기록id=버전")
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_select)
    p = sub.add_parser("finalize")
    p.add_argument("--scenario", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--final-dir", type=Path, required=True)
    p.set_defaults(func=cmd_finalize)
    p = sub.add_parser("sheet")
    p.add_argument("--scenario", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--ids", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cols", type=int, default=2)
    p.add_argument("--all-versions", action="store_true")
    p.set_defaults(func=cmd_sheet)
    p = sub.add_parser("cost")
    p.add_argument("--out-dir", type=Path, required=True)
    p.set_defaults(func=cmd_cost)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
