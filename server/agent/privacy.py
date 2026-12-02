def mask_child_name(text: str, call_name: str, child_name: str) -> str:
    names = sorted({name for name in (call_name, child_name) if name}, key=len, reverse=True)
    for name in names:
        text = text.replace(name, "{아이}")
    return text


def restore_child_name(text: str, call_name: str) -> str:
    return text.replace("{아이}", call_name or "아이")
