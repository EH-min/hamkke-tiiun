"""Phase 4(경험 중심 일기) 보조 지표. 이미 있는 실행 결과 JSON을 읽기만 하고 Gemini·Firestore를 부르지 않는다.

읽는 파일: memory_eval.py run 결과(16장면)나 replay_heldout.py 결과(dev12)의 행 목록. 두 형식이 같이 가진 값만 쓴다
(draft, attempts, retry_reasons, prompt_chars, facts, guide, subjects).

남기는 것은 숫자와 판정뿐이다. 일기 본문·사진 설명·이름은 결과에 넣지 않는다(09-privacy.md). 결과 파일은 저장소 밖에만 쓴다.
이 지표는 채택 기준(memory_eval.py score)과 따로 보는 보조 지표다. 사실 오류·잘못된 과거 연결·자연스러움·개인화는
사람 평가(memory_eval.py score)로만 판단하고 여기서는 계산하지 않는다.

사용:
  python eval/phase4_metrics.py --run V2=<v2.json> --run P32=<p32.json> --run P4=<p4.json> --out <private>/metrics.json
  python eval/phase4_metrics.py --policy-review <run.json> --scenario eval/scenarios/phase32_unseen.json --out <private>/policy.json

Phase 4.1: 상대적 시간 표현·과거 없이 쓴 일기·마지막 문장 반복·오늘 아이 행동 반영(대리)·감정 낱말·수확 권유·
후처리 훼손 의심(대리) 지표를 더했다. --policy-review는 얼린 시나리오의 Phase 3.2 기억 기대값과 Phase 4 정책 차이로만
memory_ok가 False가 된 장면을 따로 표시한다. 얼린 자동 판정(memory_eval.auto_checks)은 그대로 다시 계산해 함께 남기고,
채택 판정(score)은 바꾸지 않는다(사람 판정은 Phase 4 기억 정책 판정 규칙 문서와 score --adjudication으로 한다).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

# 기록 간격·기간(숫자 또는 날 수를 뜻하는 말 + 전/만/사이/동안). "심은 지 N일"은 따로 센다
SPAN = r"(?:\d+\s*(?:일|주)|하루|이틀|사흘|나흘|닷새|엿새|열흘|보름|일주일|며칠|한\s*주|두\s*주|한\s*달)"
PAST_DATE = re.compile(r"(?<!심은 지 )(?<![가-힣\d])" + SPAN + r"\s*(?:전|만에|만의|만이|사이|동안)")
PLANTED_DAY = re.compile(r"심은\s*지\s*(?:[가-힣]+\s+)?\d+\s*일|(?<!\d)\d+\s*일\s*째")
DATE_EXPRESSION = re.compile(PAST_DATE.pattern + "|" + PLANTED_DAY.pattern)
# 지난 기록과 잇는 말(줄 단위로 센다). 날 수가 있는 말도 과거 연결이다
PAST_LINK = re.compile(
    r"지난번|지난\s*기록|지난\s*사진|지난\s*주|이전\s*(?:사진|기록)|마지막\s*관찰|그때|그날|예전|전에는|전엔|전보다|전과|"
    r"심은\s*날(?:에|엔|에는|보다|과|의)|처음\s*남긴\s*기록|" + PAST_DATE.pattern
)
FIRST_WORD = re.compile(r"처음")
# 날 수 없이 때를 가리키는 말(Phase 4.1). "지난번"을 기계적으로 넣는지도 여기서 본다
RELATIVE_TIME = re.compile(r"지난번|지난\s*주|어제|그제|그저께|며칠\s*(?:전|만|사이)|얼마\s*전|그사이|그\s*사이|그동안|오랜만|일주일\s*(?:전|만|사이)")
# 근거가 있어야 쓰는 감정 낱말(대리 지표. 사진 설명·메모에 근거가 있는지는 사람 평가로 본다)
EMOTION = re.compile(r"행복|기뻐|기쁜|신나|신난|즐거|뿌듯|설레|신기해|좋아했|좋아하|대견|감동|아쉬")
# 관찰 일기의 수확 권유·수확 시기 판단(수확 근거가 없는 장면에서만 센다)
HARVEST_ADVICE = re.compile(r"수확해\s*(?:도|볼|봐|야)|수확할\s*(?:수\s*있|때|만큼|시기)|수확\s*시기|따\s*(?:먹어|볼|봐)|거두어\s*보|맛볼\s*수")
# 후처리가 남긴 흔적(대리): 조사로 시작하는 줄, 겹친 말, 쉼표 뒤 빈 첫머리
POSTPROC_DAMAGE = re.compile(r"^(?:의|을|를|에|과|와|은|는|이|가)\s|지난\s+지난번|^오늘,\s*지난번|\s{2,}|^,|^\.")
# 아이 행동 낱말(사진 설명에도 있어야 반영으로 센다)
ACTION_STEMS = ("물", "영양제", "자로", "재", "돋보기", "가리키", "가리켰", "만지", "만졌", "향", "맡", "그림", "따", "땄",
                "자르", "잘랐", "맛", "먹", "심", "넣", "씨앗", "솎", "옮겨", "세어", "들여다")
REPORT_TONE = re.compile(r"확인할 수 있|관찰돼|관찰됩|상태예요|상태입니다|처음 확인한 날|기록을 시작|확인됐|확인되")
CHILD_MENTION = re.compile(r"\{아이\}|(?:^|\s)(?:내가|나는|제가|저는)(?=\s)")
WORD = re.compile(r"[가-힣A-Za-z{}]+")


def _lines(draft: str) -> list[str]:
    return [line.strip() for line in draft.split("\n") if line.strip()]


def _child_action_scene(row: dict[str, Any]) -> bool:
    """작성 안내에 아이 행동 칸이 있던 장면(사진 설명에 주어가 아이인 동작이 있음)."""
    guide = row.get("guide") or {}
    return any(str(unit).startswith("아이의 행동") for unit in guide.get("쓸 수 있는 정보") or [])


def _rate(count: int, n: int) -> float | None:
    return round(count / n, 4) if n else None


def _shared_ngrams(drafts: list[str], plant_names: set[str], min_share: float = 0.25, min_count: int = 3) -> int:
    """여러 일기에 되풀이되는 낱말 세 개 묶음 수(같은 뜻 반복의 대리 지표). 식물 이름·자리표시는 뺀다."""
    seen: Counter[tuple[str, ...]] = Counter()
    for draft in drafts:
        words = [w for w in WORD.findall(draft) if w not in plant_names and w != "{아이}"]
        seen.update(set(zip(words, words[1:], words[2:])))
    threshold = max(min_count, int(len(drafts) * min_share + 0.999))
    return sum(1 for count in seen.values() if count >= threshold)


def _opening_repeats(drafts: list[str]) -> int:
    """첫 문장 첫 두 낱말이 다른 일기와 같은 일기 수."""
    heads = [" ".join(WORD.findall(_lines(d)[0])[:2]) if _lines(d) else "" for d in drafts]
    counts = Counter(h for h in heads if h)
    return sum(1 for h in heads if h and counts[h] > 1)


def _closing_repeats(drafts: list[str]) -> int:
    """마지막 문장 끝 두 낱말이 다른 일기와 같은 일기 수."""
    tails = [" ".join(WORD.findall(_lines(d)[-1])[-2:]) if _lines(d) else "" for d in drafts]
    counts = Counter(t for t in tails if t)
    return sum(1 for t in tails if t and counts[t] > 1)


def _action_reflected(row: dict[str, Any]) -> bool:
    """아이 장면에서 아이를 말한 줄에 오늘 사진 설명에도 있는 행동 낱말이 있는지(대리 지표)."""
    descriptions = " ".join(str(d) for d in row.get("descriptions") or [])
    stems = [stem for stem in ACTION_STEMS if stem in descriptions]
    return any(CHILD_MENTION.search(line) and any(stem in line for stem in stems) for line in _lines(str(row.get("draft") or "")))


def _harvest_scene(row: dict[str, Any]) -> bool:
    return str((row.get("guide") or {}).get("장면") or "").startswith("E")


def run_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    drafts = [str(row.get("draft") or "") for row in rows if row.get("draft")]
    d = len(drafts)
    plant_names = {str(row.get("plant_name") or "") for row in rows} - {""}
    plant_words = {w for name in plant_names for w in WORD.findall(name)}
    attempts = [int(row.get("attempts") or 1) for row in rows]
    prompts = [int(c) for row in rows for c in row.get("prompt_chars") or []]
    first_prompts = [int((row.get("prompt_chars") or [0])[0]) for row in rows if row.get("prompt_chars")]
    past_lines = [sum(1 for line in _lines(t) if PAST_LINK.search(line)) for t in drafts]
    child_rows = [row for row in rows if row.get("draft") and _child_action_scene(row)]
    child_first = sum(1 for row in child_rows if CHILD_MENTION.search(_lines(str(row["draft"]))[0]))
    child_any = sum(1 for row in child_rows if CHILD_MENTION.search(str(row["draft"])))
    facts = [row.get("facts") or {} for row in rows]
    guides = [row.get("guide") or {} for row in rows]
    sentences = [len(_lines(t)) for t in drafts]
    all_lines = [line for t in drafts for line in _lines(t)]
    observe_rows = [row for row in rows if row.get("draft") and not _harvest_scene(row)]
    return {
        "scenes": n,
        "drafts": d,
        "failed": n - d,
        # 일기 글(보조 지표)
        "numeric_past_date_rate": _rate(sum(bool(PAST_DATE.search(t)) for t in drafts), d),
        "planted_day_count_rate": _rate(sum(bool(PLANTED_DAY.search(t)) for t in drafts), d),
        "multi_date_expression_rate": _rate(sum(len(DATE_EXPRESSION.findall(t)) >= 2 for t in drafts), d),
        "relative_time_rate": _rate(sum(bool(RELATIVE_TIME.search(t)) for t in drafts), d),
        "past_comparison_rate": _rate(sum(c > 0 for c in past_lines), d),
        "past_sentence_rate": _rate(sum(past_lines), len(all_lines)),
        "no_past_rate": _rate(sum(c == 0 for c in past_lines), d),
        "multi_past_link_rate": _rate(sum(c > 1 for c in past_lines), d),
        "first_word_rate": _rate(sum(bool(FIRST_WORD.search(t)) for t in drafts), d),
        "report_tone_rate": _rate(sum(bool(REPORT_TONE.search(t)) for t in drafts), d),
        "shared_trigram_count": _shared_ngrams(drafts, plant_words),
        "opening_repeat_count": _opening_repeats(drafts),
        "closing_repeat_count": _closing_repeats(drafts),
        "emotion_word_rate": _rate(sum(bool(EMOTION.search(t)) for t in drafts), d),
        "harvest_advice_in_observation": sum(bool(HARVEST_ADVICE.search(str(row["draft"]))) for row in observe_rows),
        "observation_drafts": len(observe_rows),
        "postproc_damage_suspect_lines": sum(bool(POSTPROC_DAMAGE.search(line)) for line in all_lines),
        "avg_sentences": round(sum(sentences) / d, 2) if d else None,
        "sentence_hist": dict(sorted(Counter(sentences).items())),
        "avg_chars": round(sum(len(t) for t in drafts) / d, 1) if d else None,
        "child_action_scenes": len(child_rows),
        "child_first_sentence_rate": _rate(child_first, len(child_rows)),
        "child_mentioned_rate": _rate(child_any, len(child_rows)),
        "child_action_reflected_rate": _rate(sum(_action_reflected(row) for row in child_rows), len(child_rows)),
        # 호출·길이
        "rewrite_rate": _rate(sum(a > 1 for a in attempts), n),
        "draft_calls": sum(attempts),
        "retry_reasons": dict(Counter(code for row in rows for code in row.get("retry_reasons") or [])),
        "avg_prompt_chars": round(sum(prompts) / len(prompts), 1) if prompts else None,
        "avg_first_prompt_chars": round(sum(first_prompts) / len(first_prompts), 1) if first_prompts else None,
        "max_prompt_chars": max(prompts) if prompts else None,
        # 코드가 넘긴 근거(사실값·작성 안내)
        "facts_gap_days_rate": _rate(sum("지난 기록 뒤 일수" in f for f in facts), n),
        "facts_previous_look_rate": _rate(sum("지난 기록 모습" in f for f in facts), n),
        "facts_memory_rate": _rate(sum("재배 기억" in f for f in facts), n),
        "facts_day_count_rate": _rate(sum("심은 지 며칠째" in f and f["심은 지 며칠째"] != "심은 날" for f in facts), n),
        "facts_numeric_rate": _rate(sum(bool(re.search(r"\d+\s*일", json.dumps(f, ensure_ascii=False))) for f in facts), n),
        "guide_must_rate": _rate(sum("꼭 쓸 것" in g for g in guides), n),
        "guide_scene": dict(sorted(Counter(str(g.get("장면") or "")[:1] for g in guides).items())),
        # 사람 평가로만 아는 값(memory_eval.py score)
        "human_only": ["factual_errors", "wrong_past_links", "naturalness", "personalization",
                       "unsupported_emotion_or_action", "postproc_meaning_change"],
    }


# Phase 4 정책 차이로 Phase 3.2 기대 기억 종류를 일부러 주지 않는 장면(얼린 시나리오는 바꾸지 않는다).
# N1-05: 반복 가족 활동(자로 재기)은 의미 있는 변화가 있는 날에만 잇는다 → activity 없음
# N1-06·N1-06R: 첫 수확은 이른 기록 하나만 → first_sprout 없음(planting만)
POLICY_MISSING_ALLOWED = {"N1-05": {"activity"}, "N1-06": {"first_sprout"}, "N1-06R": {"first_sprout"}}


def policy_review(rows: list[dict[str, Any]], scenario: dict[str, Any]) -> list[dict[str, Any]]:
    """얼린 자동 판정을 다시 계산하고, memory_ok=False가 정책 차이(필수 기억 종류 누락)로만 생긴 장면을 따로 표시한다.
    다른 원인(금지 기록 사용·없는 과거·다른 종류 누락·금지 종류 사용)이 하나라도 있으면 policy_only=False다.
    자동 판정 값은 바꾸지 않는다. 사람 판정과 score --adjudication은 이 표를 참고할 뿐이다."""
    sys.path.insert(0, str(ROOT / "eval"))
    import memory_eval as me  # noqa: PLC0415 (얼린 도구의 판정 함수를 읽기만 한다)

    index = me.scenario_index(scenario)
    dates = me.record_dates(scenario)
    first_rows = {row["id"]: row for row in rows if row.get("kind") == "first"}
    review = []
    for row in rows:
        expect = index[row["id"]].get("expect") or {}
        auto = me.auto_checks(row, expect, dates, first_rows)
        kinds = set((row.get("memory") or {}).get("kinds") or [])
        required = set(expect.get("memory_kinds") or []) if expect.get("memory") == "required" else set()
        missing = required - kinds
        forbidden_hit = bool(kinds & set(expect.get("memory_kinds_forbidden") or [])) or (expect.get("memory") == "forbidden" and bool(kinds))
        policy_only = (
            auto["memory_ok"] is False
            and bool(missing)
            and missing <= POLICY_MISSING_ALLOWED.get(row["id"], set())
            and not forbidden_hit
            and not auto["forbidden_record_used"]
            and not auto["invented_past"]
        )
        review.append({
            "id": row["id"],
            "auto_wrong_past": auto["wrong_past_auto"],  # 얼린 자동 판정 그대로
            "auto_memory_ok": auto["memory_ok"],
            "forbidden_record_used": auto["forbidden_record_used"],
            "invented_past": auto["invented_past"],
            "missing_required_kinds": sorted(missing),
            "policy_only_memory_miss": policy_only,
            "needs_human_past_check": bool(auto["wrong_past_auto"]),  # 정책 차이여도 일기 글의 과거 연결은 사람이 본다
        })
    return review


def load_rows(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else data.get("rows") or []
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise SystemExit(f"행 목록이 아니에요: {path.name}")
    return rows


def markdown(result: dict[str, dict[str, Any]]) -> str:
    keys = [
        "scenes", "drafts", "numeric_past_date_rate", "planted_day_count_rate", "multi_date_expression_rate",
        "relative_time_rate", "past_comparison_rate", "past_sentence_rate", "no_past_rate", "multi_past_link_rate",
        "first_word_rate", "report_tone_rate", "shared_trigram_count", "opening_repeat_count", "closing_repeat_count",
        "emotion_word_rate", "harvest_advice_in_observation", "postproc_damage_suspect_lines",
        "avg_sentences", "avg_chars", "child_first_sentence_rate", "child_mentioned_rate", "child_action_reflected_rate",
        "rewrite_rate", "draft_calls", "avg_first_prompt_chars", "facts_gap_days_rate", "facts_previous_look_rate",
        "facts_memory_rate", "facts_day_count_rate", "guide_must_rate",
    ]
    labels = list(result)
    out = ["| 지표 | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    for key in keys:
        out.append(f"| {key} | " + " | ".join("" if result[l].get(key) is None else str(result[l][key]) for l in labels) + " |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--run", action="append", help="이름=결과 JSON 경로 (여러 번)")
    parser.add_argument("--policy-review", type=Path, help="memory_eval run 결과(16장면). --scenario와 함께")
    parser.add_argument("--scenario", type=Path, help="얼린 시나리오(읽기만)")
    parser.add_argument("--out", type=Path, required=True, help="결과 JSON(저장소 밖, 이미 있으면 멈춤). 같은 이름의 .md도 쓴다")
    args = parser.parse_args(argv)
    if bool(args.run) == bool(args.policy_review):
        print("--run 또는 --policy-review 중 하나만 쓰세요.", file=sys.stderr)
        return 2
    out = args.out.resolve()
    if out.is_relative_to(ROOT):
        print("결과는 저장소 밖에 써야 해요(일기 지표라도 개인 평가 자료다).", file=sys.stderr)
        return 2
    if out.exists():
        print(f"이미 있어요: {out.name}", file=sys.stderr)
        return 2
    if args.policy_review:
        if not args.scenario:
            print("--policy-review에는 --scenario가 필요해요.", file=sys.stderr)
            return 2
        review = policy_review(load_rows(args.policy_review), json.loads(args.scenario.read_text(encoding="utf-8")))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
        for item in review:
            if item["auto_wrong_past"]:
                print(item["id"], "policy_only" if item["policy_only_memory_miss"] else "other", item["missing_required_kinds"])
        return 0
    result: dict[str, dict[str, Any]] = {}
    for spec in args.run:
        label, _, path = spec.partition("=")
        if not label or not path:
            print(f"--run은 이름=경로 꼴이에요: {spec}", file=sys.stderr)
            return 2
        result[label] = {"source": Path(path).name, **run_metrics(load_rows(Path(path)))}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    out.with_suffix(".md").write_text(markdown(result), encoding="utf-8")
    print(markdown(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
