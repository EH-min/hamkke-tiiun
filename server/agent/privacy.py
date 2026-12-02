def mask_child_name(text: str, call_name: str, child_name: str) -> str:
    if call_name:
        text = text.replace(call_name, "{아이}")
    if child_name:
        text = text.replace(child_name, "{아이}")
    return text


def restore_child_name(text: str, call_name: str) -> str:
    return text.replace("{아이}", call_name or "아이")
