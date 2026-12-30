import re

OPENING = re.compile(r"""["']|//|/\*""")
# Possessive repeats accept the same strings as the frozen pattern without backtracking.
CLOSED_STRING = {quote: re.compile(rf"{quote}(?:[^{quote}\\]++|\\.)*+{quote}") for quote in ("'", '"')}
MAX_UNCLOSED = 32


def is_scannable(source: str) -> bool:
    """Whether the frozen normaliser can tokenise this source in roughly linear time.

    Its pattern rescans to the end of the source for every string or comment that never
    closes, which is quadratic and holds the GIL. This walks the same tokens and stops
    after a few of those; compilable Solidity has none.
    """
    position = unclosed = 0
    while opening := OPENING.search(source, position):
        kind = opening.group()
        if kind == "//":
            end = source.find("\n", opening.end())
            if end < 0:
                return True
        elif kind == "/*":
            end = source.find("*/", opening.end())
            end = end + 2 if end >= 0 else -1
        else:
            closed = CLOSED_STRING[kind].match(source, opening.start())
            end = closed.end() if closed else -1
        if end < 0:
            unclosed += 1
            if unclosed > MAX_UNCLOSED:
                return False
            end = opening.start() + 1
        position = end
    return True
