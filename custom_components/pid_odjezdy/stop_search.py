"""Hledání zastávek PID podle části názvu — čisté funkce bez HA."""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable


def normalize(text: str) -> str:
    """Malá písmena, bez diakritiky, interpunkce jako mezera."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-z]+", " ", plain.lower()).strip()


def search_stops(names: Iterable[str], query: str, limit: int = 40) -> list[str]:
    """Názvy zastávek, které obsahují všechna slova dotazu.

    Řazení: přesná shoda, pak název začínající dotazem, pak slovo začínající
    dotazem, nakonec ostatní; v rámci skupiny kratší a abecedně.
    """
    q = normalize(query)
    if not q:
        return []
    words = q.split()
    ranked: list[tuple[int, int, str]] = []
    for name in set(names):
        n = normalize(name)
        if not all(w in n for w in words):
            continue
        if n == q:
            rank = 0
        elif n.startswith(q):
            rank = 1
        elif any(part.startswith(words[0]) for part in n.split()):
            rank = 2
        else:
            rank = 3
        ranked.append((rank, len(name), name))
    ranked.sort()
    return [name for _, _, name in ranked[:limit]]
