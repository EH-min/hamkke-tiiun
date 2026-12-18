"""유료 호출을 하는 평가 실행의 중간 기록·재개·호출 상한 (Phase 3.2 최종 보완, research/diary-v2/08-evaluation-readiness.md §13).

memory_eval.py(analyze·run)와 replay_heldout.py가 같이 쓴다.

파일
- <out>.run.json      실행 조건(명령·모드·라벨·원본 digest·시나리오 digest·모델·서버 fingerprint 등)과 호출 상한, 상한 변경 이력, 사용량.
                      처음 시작할 때 쓰고, 이어 할 때 조건이 하나라도 다르면 멈춘다. 끝나도 지우지 않는다(사용량 기록).
- <out>.partial.jsonl 사건 줄. start(장면 시작, 예약 호출 수) → done(완료 행) 또는 error(예외, 쓴 호출 수).
                      끝나면 지운다.

호출 수 세기
- 장면 하나가 쓴 호출 = max(앱이 보낸 호출 수, 실제 HTTP 요청 수). HTTP 수는 live에서만 있다.
- error 장면도 쓴 호출을 센다. 재개 때 error 장면은 완료가 아니므로 다시 돈다.
- start만 있고 done·error가 없는 장면(프로세스가 죽음)은 예약 호출 수(장면 최대 시도)를 쓴 것으로 센다.
- 남은 호출로 장면 하나의 예약 호출 수를 못 채우면 새 장면을 시작하지 않는다(종료 코드 4).
- 이어 할 때 --max-calls는 처음 값과 같아야 한다. 바꾸려면 --approve-max-calls-change(사람의 추가 승인)를 함께 줘야 하고,
  바뀐 값과 시각은 run.json에 남는다. 도구가 스스로 상한을 늘리지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

KST = dt.timezone(dt.timedelta(hours=9))


def now_kst() -> str:
    return dt.datetime.now(KST).isoformat(timespec="seconds")


def _write_json(path: Path, value: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as file:
        file.write(json.dumps(value, ensure_ascii=False, indent=1))
        file.flush()
        os.fsync(file.fileno())
    tmp.replace(path)


def usage_of(calls: int, http: int | None) -> int:
    return max(int(calls or 0), int(http or 0))


class RunLog:
    def __init__(self, out: Path, info: dict[str, Any], reserve: int):
        self.out = out
        self.partial = out.with_name(out.name + ".partial.jsonl")
        self.info_path = out.with_name(out.name + ".run.json")
        self.info = info
        self.reserve = reserve
        self.events = self._read()

    # ------------------------------------------------------------ 열기
    @classmethod
    def open(cls, out: Path, conditions: dict[str, Any], max_calls: int | None, resume: bool,
             approve_max_calls_change: bool, reserve: int) -> "RunLog":
        """conditions: 이어 할 때 같아야 하는 실행 조건. 다르면 sys.exit."""
        partial = out.with_name(out.name + ".partial.jsonl")
        info_path = out.with_name(out.name + ".run.json")
        if out.exists():
            sys.exit(f"결과 파일이 이미 있어요: {out}")
        if partial.exists() or info_path.exists():
            if not resume:
                sys.exit(f"중단된 기록이 있어요: {partial.name}. 이어서 하려면 --resume")
            if not info_path.exists():
                sys.exit(f"실행 조건 파일({info_path.name})이 없어 이어 할 수 없어요. 새 결과 파일 이름으로 처음부터 하세요.")
            info = json.loads(info_path.read_text(encoding="utf-8"))
            old = info.get("conditions") or {}
            different = sorted(k for k in set(old) | set(conditions) if old.get(k) != conditions.get(k))
            if different:
                sys.exit("이어 하기 조건이 처음 실행과 달라요(" + ", ".join(different) + "). 같은 원본·시나리오·모델·서버·모드로만 이어 해요.")
            if info.get("max_calls") != max_calls:
                if not approve_max_calls_change:
                    sys.exit(f"호출 상한은 처음 값({info.get('max_calls')})으로만 이어 해요. 바꾸려면 추가 승인을 받은 뒤 "
                             "--approve-max-calls-change 를 함께 주세요.")
                info.setdefault("max_calls_history", []).append({"from": info.get("max_calls"), "to": max_calls, "at": now_kst()})
                info["max_calls"] = max_calls
            info["resumed"] = int(info.get("resumed") or 0) + 1
        else:
            info = {"format": 1, "created": now_kst(), "conditions": conditions, "max_calls": max_calls,
                    "max_calls_history": [], "resumed": 0, "status": "running"}
        info["status"] = "running"
        out.parent.mkdir(parents=True, exist_ok=True)
        _write_json(info_path, info)
        return cls(out, info, reserve)

    def _read(self) -> list[dict[str, Any]]:
        if not self.partial.exists():
            return []
        return [json.loads(line) for line in self.partial.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _append(self, event: dict[str, Any]) -> None:
        with self.partial.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=False) + "\n")
            file.flush()
            os.fsync(file.fileno())
        self.events.append(event)

    # ------------------------------------------------------------ 상태
    def state(self) -> dict[str, Any]:
        """키별 마지막 상태와 사용량."""
        pending: dict[str, int] = {}
        done: dict[str, dict[str, Any]] = {}
        used = http = errors = orphans = 0
        for event in self.events:
            key = event["key"]
            if event["event"] == "start":
                if key in pending:  # 앞선 start가 끝나지 않음(프로세스가 죽음): 예약만큼 센다
                    used += pending.pop(key)
                    orphans += 1
                pending[key] = int(event.get("reserve") or self.reserve)
            else:
                pending.pop(key, None)
                used += usage_of(event.get("calls", 0), event.get("http"))
                http += int(event.get("http") or 0)
                if event["event"] == "done":
                    done[key] = event["row"]
                else:
                    errors += 1
                    done.pop(key, None)
        orphans += len(pending)
        used += sum(pending.values())
        return {"done": done, "used": used, "http": http, "errors": errors, "orphans": orphans}

    def used(self) -> int:
        return self.state()["used"]

    def can_start(self) -> bool:
        cap = self.info.get("max_calls")
        return not cap or self.used() + self.reserve <= cap

    def start(self, key: str) -> None:
        self._append({"event": "start", "key": key, "reserve": self.reserve, "at": now_kst()})

    def done(self, key: str, row: dict[str, Any], calls: int, http: int | None) -> None:
        self._append({"event": "done", "key": key, "calls": calls, "http": http, "row": row})

    def error(self, key: str, exception: str, calls: int, http: int | None) -> None:
        self._append({"event": "error", "key": key, "calls": calls, "http": http, "exception": exception, "at": now_kst()})

    def stop(self, status: str) -> None:
        state = self.state()
        self.info.update({"status": status, "calls_used": state["used"], "http_requests": state["http"],
                          "error_scenes": state["errors"], "unfinished_starts": state["orphans"], "updated": now_kst()})
        _write_json(self.info_path, self.info)

    def finish(self) -> None:
        self.stop("complete")
        if self.partial.exists():
            self.partial.unlink()


def check_sdk_retry(counter: Any) -> None:
    """SDK 자동 재시도가 켜져 있으면 HTTP 요청이 앱 호출보다 많아질 수 있어 시작하지 않는다(서버 기본값은 재시도 없음)."""
    options = getattr(counter, "retry_options", None)
    if options is not None and (getattr(options, "attempts", None) or 0) != 1:
        sys.exit(f"Gemini SDK 자동 재시도가 켜져 있어요({options}). 호출 수를 보장할 수 없어 멈춰요.")


def check_http(calls: int, http: int | None) -> str | None:
    """앱 호출보다 HTTP 요청이 많으면 숨은 재시도가 있었다는 뜻이다. 다음 장면으로 넘어가지 않게 이유를 돌려준다."""
    if http is not None and http > calls:
        return f"HTTP 요청 {http}회가 앱 호출 {calls}회보다 많아요(숨은 재시도)"
    return None
