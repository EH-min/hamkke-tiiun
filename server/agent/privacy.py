import re


def mask_child_name(text: str, call_name: str, child_name: str) -> str:
    placeholder = "{아이}"
    placeholder_spans = [
        (start, start + len(placeholder))
        for start in _find_overlapping(text, placeholder)
    ]
    spans = sorted(
        (match.start(), match.start() + len(name))
        for name in {name for name in (call_name, child_name) if name}
        for match in re.finditer(f"(?={re.escape(name)})", text)
        if not any(
            match.start() < placeholder_end
            and match.start() + len(name) > placeholder_start
            for placeholder_start, placeholder_end in placeholder_spans
        )
    )
    if not spans:
        return text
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
    return "".join(parts)


def _find_overlapping(text: str, value: str) -> list[int]:
    starts = []
    start = 0
    while (found := text.find(value, start)) != -1:
        starts.append(found)
        start = found + 1
    return starts


def restore_child_name(text: str, call_name: str) -> str:
    return text.replace("{아이}", call_name or "아이")
