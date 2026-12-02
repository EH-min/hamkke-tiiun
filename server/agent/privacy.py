import re


def mask_child_name(text: str, call_name: str, child_name: str) -> str:
    placeholder = "{아이}"
    protected = "\u0000CHILD_PLACEHOLDER\u0000"
    text = text.replace(placeholder, protected)
    spans = sorted(
        (match.start(), match.start() + len(name))
        for name in {name for name in (call_name, child_name) if name}
        for match in re.finditer(f"(?={re.escape(name)})", text)
    )
    if not spans:
        return text.replace(protected, placeholder)
    merged: list[list[int]] = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    parts = []
    cursor = 0
    for start, end in merged:
        parts.extend((text[cursor:start], placeholder))
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts).replace(protected, placeholder)


def restore_child_name(text: str, call_name: str) -> str:
    return text.replace("{아이}", call_name or "아이")
