"""Questions about every path there could be: whether one set of path rows gives any path more than another does, and
whether some path is matched as asked.

Rows overlap, so comparing them one by one misses what they add up to: dropping a None row opens what it held shut.
The globs are walked together, one character at a time, and each place a path could end is resolved by ``access_of``,
the rule a run uses::

    was = [("cases/**", FileAccess.READ), ("cases/sealed/**", FileAccess.NONE)]
    opens_more(was, [("cases/**", FileAccess.READ)])      # True: cases/sealed is open now
    opens_more(was, [("cases/a/**", FileAccess.READ), was[1]])  # False: less than before
    globs = ["cases/**", "**/sealed/**"]
    some_path(globs, lambda on: len(on) == 2, needs=globs)  # True: a path both match, such as cases/sealed/a.md

It errs on the side of True: for a ``[...]`` glob, and for rows that take more than ``MOST_PLACES`` places to walk.
"""

from collections.abc import Callable, Collection

from invana.backend.policies.compiled import access_of
from invana.backend.policies.models import FileAccess

MOST_PLACES = 2_000
_ORDER = list(FileAccess)  # none · read · read_write
_ANY, _IN_FOLDER = "any", "in folder"  # a move on any character, and on any but "/"

type Rows = list[tuple[str, FileAccess]]


class _Walk:
    """One glob, as ``compiled.matches`` reads it, followed a character at a time from ``start``."""

    def __init__(self, path_glob: str) -> None:
        self.moves: list[list[tuple[str, int]]] = [[]]  # place → (the character or class it takes, the place after)
        self.skips: dict[int, int] = {}  # place → one it also stands at, without a character
        self.known: dict[tuple[frozenset[int], str], frozenset[int]] = {}
        parts = path_glob.split("/")
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            if part == "**":
                if last:
                    self._repeat(_ANY)
                elif parts[i + 1] != "**":  # (.+/)?
                    before = len(self.moves) - 1
                    self._take(_ANY)
                    self._repeat(_ANY)
                    self._take("/")
                    self.skips[before] = len(self.moves) - 1
                continue
            if part == "*":  # a whole folder or file name: at least one character
                self._take(_IN_FOLDER)
            for c in part:
                if c == "*":
                    self._repeat(_IN_FOLDER)
                else:
                    self._take(_IN_FOLDER if c == "?" else c)
            if not last:
                self._take("/")
        self.start = self._closed({0})

    def _take(self, what: str) -> None:
        self.moves.append([])
        self.moves[-2].append((what, len(self.moves) - 1))

    def _repeat(self, what: str) -> None:
        self.moves[-1].append((what, len(self.moves) - 1))

    def _closed(self, places: set[int]) -> frozenset[int]:
        found = set(places)
        for place in sorted(places):  # a skip only goes forward, and may land on another
            while (place := self.skips.get(place, -1)) >= 0:
                found.add(place)
        return frozenset(found)

    def step(self, places: frozenset[int], c: str) -> frozenset[int]:
        """Where ``places`` lead on the character ``c``."""
        if (known := self.known.get((places, c))) is None:
            takes = {c, _ANY} if c == "/" else {c, _ANY, _IN_FOLDER}
            known = self._closed({after for p in places for what, after in self.moves[p] if what in takes})
            self.known[places, c] = known
        return known

    def ends(self, places: frozenset[int]) -> bool:
        """Whether a path that stops at ``places`` matches the glob."""
        return len(self.moves) - 1 in places


def opens_more(was: Rows, now: Rows) -> bool:
    """Whether some path of one store gets more from the rows ``now`` than from ``was``."""
    if set(was) == set(now) or all(access is FileAccess.NONE for _, access in now):
        return False
    return some_path(
        [g for g, _ in [*was, *now]],
        lambda on: _ORDER.index(given(now, on)) > _ORDER.index(given(was, on)),
        needs=[g for g, access in now if access is not FileAccess.NONE],
    )


def given(rows: Rows, on: Collection[str]) -> FileAccess:
    """What ``rows`` give a path that the globs ``on`` match."""
    return access_of([(g, access) for g, access in rows if g in on])


def decider(rows: Rows, on: Collection[str]) -> str | None:
    """The glob of ``rows`` that decides a path the globs ``on`` match: the most specific; None when a ``none`` or no
    row does."""
    if given(rows, on) is FileAccess.NONE:
        return None
    return max((g for g, _ in rows if g in on), key=lambda g: len(g.replace("*", "")))


def some_path(
    globs: Collection[str], wanted: Callable[[frozenset[str]], bool], *, needs: Collection[str], under: str = ""
) -> bool:
    """Whether there could be a path starting with ``under`` whose matching ``globs`` are ``wanted``.

    ``needs``: globs of which every wanted path matches at least one, so the walk stops where none of them can.
    """
    globs = list(dict.fromkeys(globs))
    if not needs:
        return False
    if any("[" in g for g in globs):
        return True
    walks = [_Walk(g) for g in globs]
    opening = [globs.index(g) for g in needs]
    named = {c for g in globs for c in g} - {"*", "?"} | {"/"}
    other = next(chr(i) for i in range(ord("a"), ord("a") + len(named) + 1) if chr(i) not in named)
    begin = tuple(w.start for w in walks)
    for c in under:
        begin = tuple(w.step(p, c) for w, p in zip(walks, begin, strict=True))
    if not any(begin[i] for i in opening):
        return False
    seen, todo = {begin}, [begin]
    while todo:
        places = todo.pop()
        if wanted(frozenset(g for g, w, p in zip(globs, walks, places, strict=True) if w.ends(p))):
            return True
        for c in (*named, other):
            after = tuple(w.step(p, c) for w, p in zip(walks, places, strict=True))
            if after in seen or not any(after[i] for i in opening):  # been there, or nothing now opens it
                continue
            if len(seen) >= MOST_PLACES:
                return True
            seen.add(after)
            todo.append(after)
    return False
