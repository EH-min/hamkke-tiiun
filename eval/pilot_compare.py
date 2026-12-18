"""파일럿 비교 결과 만들기 (Phase 2.1). research/diary-v2/02-draft-quality.md 13절.

replay_heldout.py로 같은 재구성 입력에서 돌린 변경 전(before)·변경 후(after) 결과 두 파일을 받아
1) 두 버전의 입력 상태(input_state)가 장면마다 같은지 확인한다. 다르면 아무것도 만들지 않고 멈춘다.
2) 저장소 밖 비공개 폴더에 사람 검토용 파일을 만든다.
   - blind.html · blind.csv: 장면마다 글 1·글 2의 순서를 무작위로 섞은 블라인드 검토표(버전 이름 없음)
   - answer_key.json: 글 1·글 2가 어느 버전인지 적은 정답표(검토가 끝난 뒤에만 연다)
   - compare.html: 버전 이름을 밝힌 전체 비교표(문장·글자 수, 근거, 시간, 재작성, 토큰, 주의)
   - input_check.json · summary.json: 입력 대조 결과와 자동 지표
일기 원문은 이 폴더의 파일에만 쓴다. 콘솔에는 개수와 경로만 쓴다. mock·dry-run 결과는 화면 맨 위에 MOCK이라고 표시한다.

Phase 3.2: 두 결과의 모든 행에 source_digest가 있으면 원본 입력(source_input)으로 동일성을 본다(basis "source").
버전이 계산한 파생 값(derived: 지난 기록 모습·재배 기억·사실값·안내·프롬프트)의 차이는 멈출 이유가 아니라 평가 항목으로
input_check.json의 derived_different_fields에 남긴다. 한쪽이라도 source_digest가 없으면(예전 결과) 예전처럼 input_state로 본다.

사용 예: python eval/pilot_compare.py --before <밖>/before_live.json --after <밖>/after_live.json --out-dir <밖>/review --seed 20261217
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import random
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from draft_metrics import CHILD_LINE, REVIEW_COLUMNS, char_count, row_metrics, sentences, summarize  # noqa: E402
from replay_heldout import REPO_ROOT, is_inside  # noqa: E402

FACT_KINDS = ("심은 지 며칠째", "처음 달성한 단계", "지난 기록 모습", "다음에 올 일")
BLIND_EXTRA = ("더 나은 글(1/2/같음)",)


def key_of(row: dict[str, Any]) -> tuple[str, str, int]:
    return (row["set"], row["name"], int(row.get("run") or 1))


def load(path: Path) -> dict[tuple[str, str, int], dict[str, Any]]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for row in rows:
        if "input_digest" not in row:
            sys.exit(f"{path.name}: input_digest가 없어요. Phase 2.1 replay_heldout.py로 다시 만드세요.")
        out[key_of(row)] = row
    return out


def comparison_basis(before: dict, after: dict) -> str:
    """두 결과 모두 source_digest가 있으면 "source", 아니면 예전 방식 "input_state"."""
    rows = [*before.values(), *after.values()]
    return "source" if rows and all("source_digest" in row for row in rows) else "input_state"


def _different(left: dict, right: dict) -> list[str]:
    return sorted(name for name in set(left) | set(right) if left.get(name) != right.get(name))


def check_inputs(before: dict, after: dict) -> dict[str, Any]:
    """장면마다 입력을 대조한다. 다른 값은 이름만 남긴다(값은 일기·설명이 들어갈 수 있어 쓰지 않음)."""
    problems: list[str] = []
    basis = comparison_basis(before, after)
    state_key, digest_key = ("source_input", "source_digest") if basis == "source" else ("input_state", "input_digest")
    modes = {row["mode"] for row in [*before.values(), *after.values()]}
    if len(modes) != 1:
        problems.append(f"모드가 섞였어요: {sorted(modes)}")
    if set(before) != set(after):
        problems.append(f"장면이 달라요: before만 {len(set(before) - set(after))}건, after만 {len(set(after) - set(before))}건")
    scenes = []
    for key in sorted(set(before) & set(after)):
        b, a = before[key], after[key]
        diff = _different(b[state_key], a[state_key])
        same = b[digest_key] == a[digest_key] and not diff
        if not same:
            problems.append(f"{key[1]} run{key[2]}: 입력이 달라요({', '.join(diff) or 'digest'})")
        scene = {"set": key[0], "name": key[1], "run": key[2], "same": same, "different_fields": diff, "digest": b[digest_key]}
        if basis == "source":
            # 예전 input_digest로 봤다면 이 장면을 비교에서 뺐을지(파생 값이 섞여 있어서)
            scene["legacy_input_same"] = b.get("input_digest") == a.get("input_digest")
            scene["derived_different_fields"] = _different(b.get("derived") or {}, a.get("derived") or {})
        scenes.append(scene)
    first = next(iter(before.values())) if before else {}
    return {
        "ok": not problems, "problems": problems, "basis": basis,
        "mode": sorted(modes)[0] if len(modes) == 1 else None, "scenes": scenes,
        "checked_fields": sorted(first.get(state_key) or {}),
        "legacy_input_excluded": sum(1 for scene in scenes if scene.get("legacy_input_same") is False),
        "provenance": next(iter(after.values())).get("input_provenance") if after else None,
        "versions": {
            label: sorted({(r.get("server_fingerprint"), r.get("server_verified_commit")) for r in rows.values()}, key=str)
            for label, rows in (("before", before), ("after", after))
        },
    }


def target_sentences(row: dict[str, Any]) -> str:
    guide = row.get("guide") or {}
    return str(guide.get("문장 수") or "-")


def evidence_given(row: dict[str, Any]) -> list[str]:
    kinds = [name for name in FACT_KINDS if name in (row.get("facts") or {})]
    if row.get("stage_reason_sent"):
        kinds.append("stage_reason")
    if row.get("change_sent"):
        kinds.append("change")
    if any("아이" in text for text in row.get("descriptions") or []):
        kinds.append("사진 속 아이")
    return kinds


def warnings(row: dict[str, Any]) -> list[str]:
    if row.get("draft") is None:
        return [f"실패({row.get('error') or '일기 없음'})"]
    m = row_metrics(row)
    out = []
    if m["product_name_error"]:
        out.append("등록 이름")
    if m["day_error"]:
        out.append("날 수")
    if m["cliches"]:
        out.append("상투 표현 " + ",".join(m["cliches"]))
    if all(s == "plant" for s in row.get("subjects") or []) and any(CHILD_LINE.search(line) for line in row["draft"].split("\n")):
        out.append("아이 없는 사진에 아이 문장")
    if m["past_expected"] and not m["past_used"]:
        out.append("지난 기록 근거 안 씀")
    if m["child_action_expected"] and not m["child_action_written"]:
        out.append("아이 행동 안 씀")
    return out


def tokens(row: dict[str, Any]) -> str:
    usage = row.get("usage") or []
    if not usage:
        return "-"
    return f"{sum(u.get('input_tokens', 0) for u in usage)} / {sum(u.get('output_tokens', 0) for u in usage)}"


def cell(row: dict[str, Any]) -> dict[str, Any]:
    draft = row.get("draft")
    return {
        "draft": draft, "sentences": len(sentences(draft or "")) if draft else 0, "chars": char_count(draft or "") if draft else 0,
        "evidence": evidence_given(row), "elapsed_ms": row.get("elapsed_ms"), "attempts": row.get("attempts"),
        "retry_reasons": row.get("retry_reasons") or [], "tokens": tokens(row), "warnings": warnings(row),
    }


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def draft_html(text: str | None) -> str:
    return "<br>".join(esc(line) for line in text.split("\n")) if text else "<em>(일기 없음)</em>"


PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:-apple-system,'Apple SD Gothic Neo',sans-serif;margin:24px;line-height:1.5}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:6px;vertical-align:top;font-size:14px}}
th{{background:#f3f3f3}}.banner{{background:#b00020;color:#fff;padding:8px 12px;font-weight:bold}}.small{{color:#555;font-size:12px}}</style>
</head><body>{banner}<h1>{title}</h1><p class="small">{note}</p>{body}</body></html>"""


def banner(mode: str) -> str:
    if mode == "live":
        return ""
    return f'<div class="banner">MOCK · {esc(mode)}: 실제 Gemini 출력이 아니다. 새 프롬프트의 품질을 판단하는 데 쓰지 않는다.</div>'


def scene_label(index: int) -> str:
    return f"P{index:02d}"


def build(before: dict, after: dict, seed: int, mode: str) -> tuple[str, list[list[Any]], dict[str, Any], str]:
    rng = random.Random(seed)
    blind_rows, compare_rows, csv_rows = [], [], []
    answer: dict[str, Any] = {"seed": seed, "mode": mode, "scenes": {}}
    for index, key in enumerate(sorted(before), start=1):
        b, a = before[key], after[key]
        label = scene_label(index)
        first, second = ("before", "after") if rng.random() < 0.5 else ("after", "before")
        answer["scenes"][label] = {"scene": key[1], "run": key[2], "글 1": first, "글 2": second}
        pair = {"before": b, "after": a}
        desc = " / ".join(b.get("descriptions") or [])
        blind_rows.append(
            f"<tr><td>{label}<br>{esc(key[1])}</td><td>{esc(desc)}</td>"
            + "".join(f"<td>{draft_html(pair[v].get('draft'))}<div class='small'>{cell(pair[v])['sentences']}문장 · {cell(pair[v])['chars']}자</div></td>" for v in (first, second))
            + "</tr>"
        )
        csv_rows.append([label, key[1], desc, *[(pair[v].get("draft") or "(일기 없음)").replace("\n", " / ") for v in (first, second)],
                         *[""] * (len(REVIEW_COLUMNS) * 2 + len(BLIND_EXTRA))])
        cb, ca = cell(b), cell(a)
        compare_rows.append(
            f"<tr><td>{label}<br>{esc(key[1])}</td><td>{esc(target_sentences(a))}</td>"
            + "".join(
                f"<td>{draft_html(c['draft'])}</td><td>{c['sentences']}문장<br>{c['chars']}자</td><td>{esc(', '.join(c['evidence']) or '-')}</td>"
                f"<td>{esc(c['elapsed_ms'] if c['elapsed_ms'] is not None else '-')}</td><td>{esc(c['attempts'])}<br><span class='small'>{esc(', '.join(c['retry_reasons']))}</span></td>"
                f"<td>{esc(c['tokens'])}</td><td>{esc(', '.join(c['warnings']) or '-')}</td>"
                for c in (cb, ca)
            )
            + "</tr>"
        )
    cols = "<th>사진 설명(1차 분석)</th><th>글 1</th><th>글 2</th>"
    blind = PAGE.format(
        title="일기 블라인드 검토", banner=banner(mode),
        note=f"글 1·글 2의 순서는 장면마다 무작위다(seed {seed}). 정답표(answer_key.json)는 검토를 마친 뒤 연다. 점수는 blind.csv에 적는다.",
        body=f"<table><tr><th>장면</th>{cols}</tr>{''.join(blind_rows)}</table>",
    )
    head = "".join(f"<th>{v} 일기</th><th>분량</th><th>제공 근거</th><th>시간(ms)</th><th>시도·재작성 이유</th><th>토큰 입력/출력</th><th>주의</th>" for v in ("기존(before)", "개선(after)"))
    compare = PAGE.format(
        title="일기 파일럿 비교(버전 공개)", banner=banner(mode),
        note="목표 문장 수는 개선 버전의 작성 안내 값이다(도전 목표, 배포 차단 조건 아님). 제공 근거는 모델에 넘긴 값이고, 주의는 자동 판정이다.",
        body=f"<table><tr><th>장면</th><th>목표 문장</th>{head}</tr>{''.join(compare_rows)}</table>",
    )
    return blind, csv_rows, answer, compare


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="파일럿 변경 전·후 비교 결과 만들기")
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True, help="저장소 밖 비공개 폴더(없거나 비어 있어야 함)")
    parser.add_argument("--seed", type=int, default=20261217)
    args = parser.parse_args(argv)
    if is_inside(args.out_dir, REPO_ROOT):
        sys.exit("비교 결과에는 일기 원문이 들어가요. 저장소 밖 비공개 폴더를 쓰세요.")
    if args.out_dir.exists() and any(args.out_dir.iterdir()):
        sys.exit(f"폴더가 비어 있지 않아요: {args.out_dir}")
    before, after = load(args.before), load(args.after)
    check = check_inputs(before, after)
    if not check["ok"]:
        print(json.dumps({"ok": False, "problems": check["problems"]}, ensure_ascii=False, indent=1), file=sys.stderr)
        return 2
    mode = check["mode"]
    blind, csv_rows, answer, compare = build(before, after, args.seed, mode)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "input_check.json").write_text(json.dumps(check, ensure_ascii=False, indent=1), encoding="utf-8")
    (args.out_dir / "blind.html").write_text(blind, encoding="utf-8")
    (args.out_dir / "compare.html").write_text(compare, encoding="utf-8")
    (args.out_dir / "answer_key.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1), encoding="utf-8")
    with (args.out_dir / "blind.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["장면", "장면 이름", "사진 설명", "글 1", "글 2",
                         *[f"글 1 {c}" for c in REVIEW_COLUMNS], *[f"글 2 {c}" for c in REVIEW_COLUMNS], *BLIND_EXTRA])
        writer.writerows(csv_rows)
    summary = {"mode": mode, "before": summarize(before.values()), "after": summarize(after.values())}
    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"입력 동일 {len(check['scenes'])}/{len(check['scenes'])}장면(기준 {check['basis']}), 모드 {mode}. 결과 6개 → {args.out_dir}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
