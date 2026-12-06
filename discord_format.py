"""Fit long text into Discord embeds: 1,024 chars per field, 25 fields and 6,000 chars per embed."""
from typing import List, Optional, Tuple

Field = Tuple[str, str]


def _cut_point(text: str, limit: int) -> int:
    """Where to cut text so the first part is <= limit: paragraph, then line, then space, else hard."""
    for sep in ("\n\n", "\n", " "):
        i = text.rfind(sep, 0, limit + 1)
        if i > 0:
            return i
    return limit


def split_field(name: str, text: Optional[str], limit: int = 1024) -> List[Field]:
    """Split one field's text into fields of at most `limit` chars; later ones named '<name> (cont.)'."""
    if not text:
        return []
    parts, rest = [], text
    while len(rest) > limit:
        cut = _cut_point(rest, limit)
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        parts.append(rest)
    return [(name if i == 0 else f"{name} (cont.)", p) for i, p in enumerate(parts)]


def pack_embeds(fields: List[Field], max_fields: int = 25, max_chars: int = 5500) -> List[List[Field]]:
    """Group fields, in order, into embeds that stay under Discord's per-embed limits
    (max_chars leaves room for the title)."""
    embeds: List[List[Field]] = [[]]
    size = 0
    for name, value in fields:
        n = len(name) + len(value)
        if embeds[-1] and (len(embeds[-1]) >= max_fields or size + n > max_chars):
            embeds.append([])
            size = 0
        embeds[-1].append((name, value))
        size += n
    return [e for e in embeds if e]
