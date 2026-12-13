"""평가 결과 파일을 안전하게 남긴다. 이미 있는 결과는 절대 덮어쓰지 않는다."""
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


def write_new_json(path: Path, data: Any) -> None:
    """다 쓴 JSON을 새 파일로만 공개한다. 같은 이름 파일이 있으면(다른 실행이 그사이 만든 경우 포함)
    FileExistsError를 내고 기존 파일은 그대로 둔다. 같은 폴더 임시 파일을 하드 링크로 붙여 원자적으로 만든다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, ensure_ascii=False, indent=1))
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_result_keeping_existing(path: Path, data: Any) -> Path:
    """결과를 path에 쓴다. 그사이 다른 실행이 같은 이름으로 먼저 썼으면 KST 시각을 붙인 새 이름으로 남긴다.
    실제로 쓴 경로를 돌려준다. 어느 쪽 결과도 잃지 않는다."""
    path = Path(path)
    try:
        write_new_json(path, data)
        return path
    except FileExistsError:
        stamp = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y%m%d-%H%M%S-%f")
        fallback = path.with_name(f"{path.stem}-{stamp}{path.suffix}")
        write_new_json(fallback, data)
        return fallback
