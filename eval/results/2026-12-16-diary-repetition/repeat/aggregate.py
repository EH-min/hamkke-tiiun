"""5회 반복 결과 집계: 단계 일치와 일기 반복·오류 패턴."""
import json, re, sys, glob, statistics
from collections import Counter, defaultdict

R = sys.argv[1]
BANNED = json.load(open(sys.argv[2], encoding="utf-8"))
BANNED = BANNED if isinstance(BANNED, list) else [p for v in BANNED.values() for p in (v if isinstance(v, list) else [])]

PATTERNS = {
    "심은 지": r"심은 지",
    "풍성": r"풍성",
    "웃으": r"웃으",
    "지난번/지난 기록": r"지난번|지난 기록|지난주",
    "관리 안내(영양제·솎아·수확일)": r"영양제|솎아주기를|수확 예정|\d+월 \d+일|평균 성장",
    "계획 문장(~봐요)": r"봐요\.?$",
    "보고서 말투": r"확인할 수 있어요|모습을 확인",
}
BROKEN = re.compile(r"^(만인데|만에|째|,)|^\S{0,2},")


def load(prefix):
    runs = []
    for path in sorted(glob.glob(f"{R}/{prefix}_run*.json")):
        runs.append(json.load(open(path, encoding="utf-8")))
    return runs


def summarize(prefix):
    runs = load(prefix)
    print(f"\n===== {prefix}: {len(runs)}회 =====")
    stage_ok, scene_stage = [], defaultdict(Counter)
    per_run = defaultdict(list)
    for run in runs:
        ok = 0
        for row in run:
            scene_stage[row["name"]][row["saved_step"]] += 1
            ok += row["saved_step"] == row["expected_step"]
        stage_ok.append(ok)
        drafts = [row.get("draft") or "" for row in run]
        per_run["실패"].append(sum(1 for row in run if not row.get("draft")))
        per_run["다시 쓰기"].append(sum(max(row.get("draft_attempts", 1) - 1, 0) for row in run))
        per_run["평균 줄"].append(round(sum(len(d.split("\n")) for d in drafts if d) / max(1, sum(1 for d in drafts if d)), 2))
        for name, pat in PATTERNS.items():
            per_run[name].append(sum(1 for d in drafts for line in d.split("\n") if re.search(pat, line)))
        per_run["금지 표현"].append(sum(1 for d in drafts for p in BANNED if p in d))
        per_run["깨진 줄"].append(sum(1 for d in drafts for line in d.split("\n") if BROKEN.search(line.strip()) or (line.strip() and not line.strip().endswith((".", "!", "?")))))
        # 같은 첫 문장이 여러 장면에 반복된 수
        firsts = Counter(d.split("\n")[0] for d in drafts if d)
        per_run["같은 첫 줄 중복"].append(sum(c - 1 for c in firsts.values() if c > 1))
    print("단계 일치 (12장면 중):", stage_ok)
    for name, counts in scene_stage.items():
        exp = next(row["expected_step"] for row in runs[0] if row["name"] == name)
        if counts[exp] != len(runs):
            print(f"  {name}: 기대 {exp}, 결과 {dict(counts)}")
    for name, vals in per_run.items():
        print(f"{name:28s} {vals}  평균 {statistics.mean(vals):.2f}")
    return runs


if __name__ == "__main__":
    for prefix in sys.argv[3:]:
        summarize(prefix)
