"""일기 초안 품질 지표 (자동 판정). research/diary-v2/02-draft-quality.md 9절.

입력: replay_heldout.py 결과(JSON 목록) 또는 held-out 원래 결과(out/after_*_run*.json, --heldout-original).
자동 판정은 글자·패턴으로 세는 값이다. 사실성·주체 정확도·문체 자연스러움은 사람이 사진과 대조해 판정한다(--review-csv).

용어
- 논리 문장: 마침표·물음표·느낌표로 끝나는 단위. 서버는 한 문장을 한 줄로 저장한다(lines 배열을 \\n으로 이음).
- 표시 줄: 저장된 \\n 줄 수. 앱 화면에서는 폭에 따라 더 접히므로 실제 표시 줄은 여기서 재지 않는다.
- 글자 수: {아이}를 두 글자("아이")로 바꾼 뒤 줄바꿈을 뺀 길이. 실제 호칭 길이에 따라 몇 글자 달라진다.

사용 예: python eval/draft_metrics.py after_mock.json before_mock.json
         python eval/draft_metrics.py --heldout-original <held-out>/out/after_A_run1.json <held-out>/out/after_B_run1.json --scenes pilot
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

SENTENCE = re.compile(r"[^.!?\n]+[.!?]*")
PRODUCT_NAME = re.compile(r"[가-힣]+\([^)]*색\)")
ZERO_DAY = re.compile(r"(?<!\d)0\s*일\s*째")
DAY_ORDINAL = re.compile(r"심은 지\s*(\d+)\s*일\s*째")
CHILD_LINE = re.compile(r"\{아이\}|(?:^|,\s*)(?:[^\s,]+\s)?(?:내가|나는)\s")
# 사진 설명의 아이 동작(서버 graph.DESC_ACTION과 같은 뜻의 낱말). 초안 쪽은 과거형까지 본다
DESC_ACTION = re.compile(r"붓|넣|가리키|만지|맛보|먹|재고|대고|자르|따고|따서|담고|담아|들고|맡|냄새|돋보기|그림|그리는|세고|심고|뿌리|물을 주|물뿌리개|다듬|올려|자를")
DRAFT_ACTION = re.compile(
    r"부었|붓|넣었|넣고|가리켰|가리키|만졌|만지|맛봤|맛보|먹었|먹어|재 봤|재어|쟀|대고|잘랐|자르|땄|따서|담았|담아|들고|들었|맡았|맡으|냄새"
    r"|돋보기|그렸|그림|셌|세어|심었|심고|뿌렸|뿌려|물을 줬|물을 주|다듬|올려|자로|자를"
)
PAST_LINK = re.compile(r"지난번|지난 기록|전에는|그때|였는데|이었는데|던 자리|보다 더")
CLICHES = ("무럭무럭", "소중한 추억", "행복한 시간", "기다려 봐요", "풍성해졌", "앞으로가 기대", "신기해")
REVIEW_COLUMNS = ("사진과 맞음(O/X)", "주체 구분 맞음(O/X)", "지어낸 내용", "문체(자연/어색)", "고치지 않고 저장(O/X)", "메모")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE.findall(text or "") if s.strip()]


def char_count(text: str) -> int:
    return len((text or "").replace("{아이}", "아이").replace("\n", ""))


def from_heldout_row(row: dict[str, Any], scene_set: str = "", run: str = "") -> dict[str, Any]:
    """held-out 원래 결과 행을 replay 결과 모양으로 바꾼다. subject는 없어 설명의 "아이가"로 짐작한다."""
    return {
        "set": scene_set, "name": row["name"], "run": run, "label": "heldout-original", "mode": "live-original",
        "facts": row.get("facts") or {}, "descriptions": row.get("photos") or [],
        "subjects": ["both" if "아이" in text else "plant" for text in row.get("photos") or []],
        "attempts": row.get("draft_attempts", 1), "draft": row.get("draft"), "error": row.get("draft_error"),
        "prompt_chars": [], "usage": [],
    }


def row_metrics(row: dict[str, Any]) -> dict[str, Any]:
    draft = row.get("draft") or ""
    sents = sentences(draft)
    facts = row.get("facts") or {}
    descriptions = row.get("descriptions") or []
    child_action_in_photo = any("아이" in text and DESC_ACTION.search(text) for text in descriptions)
    child_lines = [line for line in draft.split("\n") if CHILD_LINE.search(line)]
    day = facts.get("심은 지 며칠째", "")
    wrong_day = bool(ZERO_DAY.search(draft))
    if day.endswith("일째"):
        wrong_day = wrong_day or any(f"{n}일째" != day for n in DAY_ORDINAL.findall(draft))
    elif day == "심은 날":
        wrong_day = wrong_day or bool(DAY_ORDINAL.search(draft))
    elif facts:
        wrong_day = wrong_day or "심은 지" in draft
    return {
        "failed": row.get("draft") is None,
        "sentences": len(sents),
        "display_lines": len([line for line in draft.split("\n") if line.strip()]),
        "chars": char_count(draft),
        "child_action_expected": child_action_in_photo,
        "child_action_written": bool(child_action_in_photo and any(DRAFT_ACTION.search(line) for line in child_lines)),
        "past_expected": "지난 기록 모습" in facts,
        "past_used": "지난 기록 모습" in facts and bool(PAST_LINK.search(draft)),
        "product_name_error": bool(PRODUCT_NAME.search(draft)),
        "day_error": wrong_day,
        "rewritten": int(row.get("attempts") or 1) > 1,
        "first_words": (sents[0][:8] if sents else ""),
        "endings": [s[-4:] for s in sents],
        "cliches": [c for c in CLICHES if c in draft],
    }


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def summarize(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(rows)
    metrics = [row_metrics(row) for row in rows]
    ok = [m for m in metrics if not m["failed"]]
    counts = Counter(min(m["sentences"], 4) for m in ok)
    chars = [m["chars"] for m in ok]
    endings = Counter(e for m in ok for e in m["endings"])
    total_endings = sum(endings.values())
    # 같은 실행 묶음(label·run) 안에서 첫 8글자가 같은 일기 비율
    groups: dict[tuple, list[str]] = {}
    for row, m in zip(rows, metrics):
        if not m["failed"]:
            groups.setdefault((row.get("label"), row.get("run"), row.get("set")), []).append(m["first_words"])
    dup = sum(len(v) - len(set(v)) for v in groups.values())
    expected_child = [m for m in ok if m["child_action_expected"]]
    expected_past = [m for m in ok if m["past_expected"]]
    prompts = [c for row in rows for c in row.get("prompt_chars") or []]
    usage = [u for row in rows for u in row.get("usage") or [] if u]
    return {
        "n": len(rows),
        "failure_rate": _ratio(len(rows) - len(ok), len(rows)),
        "sentences_mean": round(statistics.mean(m["sentences"] for m in ok), 2) if ok else None,
        "sentence_share": {f"{k}{'+' if k == 4 else ''}": _ratio(counts.get(k, 0), len(ok)) for k in (1, 2, 3, 4)},
        "display_lines_mean": round(statistics.mean(m["display_lines"] for m in ok), 2) if ok else None,
        "chars_mean": round(statistics.mean(chars), 1) if chars else None,
        "chars_median": statistics.median(chars) if chars else None,
        "chars_90_130": _ratio(sum(90 <= c <= 130 for c in chars), len(chars)),
        "child_action_rate": _ratio(sum(m["child_action_written"] for m in expected_child), len(expected_child)),
        "child_action_denominator": len(expected_child),
        "past_use_rate": _ratio(sum(m["past_used"] for m in expected_past), len(expected_past)),
        "past_use_denominator": len(expected_past),
        "same_opening_dups": dup,
        "top_endings": [(e, _ratio(c, total_endings)) for e, c in endings.most_common(3)],
        "product_name_errors": sum(m["product_name_error"] for m in ok),
        "day_errors": sum(m["day_error"] for m in ok),
        "rewrite_rate": _ratio(sum(m["rewritten"] for m in metrics), len(metrics)),
        "cliches": dict(Counter(c for m in ok for c in m["cliches"])),
        "draft_calls": len(prompts) or None,
        "prompt_chars_mean": round(statistics.mean(prompts)) if prompts else None,
        "tokens": {key: sum(u.get(key, 0) for u in usage) for key in ("input_tokens", "output_tokens", "total_tokens")} if usage else None,
        "note": "자동 판정. 사실성·주체·문체는 사람 검토(review CSV)로 따로 본다. 토큰은 live 모드에서만 측정된다.",
    }


def write_review_csv(rows: Iterable[dict[str, Any]], path: Path) -> None:
    """사람 검토표. 사진 설명과 일기만 넣고 빈 칸을 둔다(이름·경로 없음)."""
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["label", "run", "scene", "사진 설명", "일기", *REVIEW_COLUMNS])
        for row in rows:
            writer.writerow([row.get("label"), row.get("run"), row.get("name"), " / ".join(row.get("descriptions") or []),
                             (row.get("draft") or "(실패)").replace("\n", " / "), *[""] * len(REVIEW_COLUMNS)])


def load(paths: list[Path], heldout_original: bool) -> list[dict[str, Any]]:
    rows = []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        if heldout_original:
            parts = path.stem.split("_")  # after_A_run1
            rows.extend(from_heldout_row(row, parts[1] if len(parts) > 2 else "", parts[-1]) for row in data)
        else:
            rows.extend(data)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="일기 초안 자동 지표")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--heldout-original", action="store_true", help="held-out 원래 결과 파일 형식")
    parser.add_argument("--review-csv", type=Path, help="사람 검토표를 쓸 경로(이미 있으면 멈춤)")
    parser.add_argument("--scenes", help="pilot(replay_heldout.PILOT_SCENES) 또는 쉼표로 나열한 장면 이름만 센다")
    args = parser.parse_args(argv)
    if args.review_csv:
        from replay_heldout import REPO_ROOT, is_inside  # noqa: PLC0415  (같은 eval 폴더)

        if is_inside(args.review_csv, REPO_ROOT):
            sys.exit("검토표에는 일기 원문이 들어가요. 저장소 밖 비공개 폴더에 쓰세요.")
    rows = load(args.paths, args.heldout_original)
    if args.scenes:
        from replay_heldout import PILOT_SCENES  # noqa: PLC0415  (같은 eval 폴더)

        wanted = set(PILOT_SCENES) if args.scenes == "pilot" else set(args.scenes.split(","))
        rows = [row for row in rows if row.get("name") in wanted]
    print(json.dumps(summarize(rows), ensure_ascii=False, indent=1))
    if args.review_csv:
        if args.review_csv.exists():
            sys.exit(f"검토표가 이미 있어요: {args.review_csv}")
        write_review_csv(rows, args.review_csv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
