from collections.abc import Callable, Sequence
from typing import Literal

from .parsing import Section

Strategy = Literal["fixed", "recursive", "token", "heading"]
Offsets = Callable[[str], Sequence[tuple[int, int]]]


def chunk_sections(
    sections: list[Section],
    offsets: Offsets,
    size: int = 400,
    overlap: int = 60,
    strategy: Strategy = "recursive",
) -> list[Section]:
    if not 0 <= overlap < size <= 500:
        raise ValueError("Require 0 <= overlap < size <= 500")
    chunks = []
    for section in sections:
        text = section.text
        tokens = offsets(text)
        if not tokens:
            continue
        start = 0
        while start < len(tokens):
            stop = min(start + size, len(tokens))
            if stop < len(tokens) and strategy in {"recursive", "heading"}:
                floor = start + max(size // 2, overlap + 1)
                for candidate in range(stop, floor, -1):
                    gap = text[tokens[candidate - 1][1] : tokens[candidate][0]]
                    previous = text[tokens[candidate - 1][1] - 1]
                    if "\n" in gap or (strategy == "recursive" and previous in ".!?"):
                        stop = candidate
                        break
            left = tokens[start][0]
            right = tokens[stop - 1][1]
            if strategy == "fixed":
                character_limit = size * 4
                while stop > start + 1 and right - left > character_limit:
                    stop -= 1
                    right = tokens[stop - 1][1]
            chunks.append(Section(text[left:right], section.page, section.heading))
            if stop == len(tokens):
                break
            start = max(start + 1, stop - overlap)
    return chunks
