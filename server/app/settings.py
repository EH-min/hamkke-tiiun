import os


def is_local() -> bool:
    return os.getenv("LOCAL", "false").strip().lower() == "true"


def get_setting(name: str, *, default: str = "") -> str:
    return os.getenv(name, default).strip()
