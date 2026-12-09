"""What typed Cypher and Gremlin share: tokens with their line and column, a reader, and the plan it builds.

Both languages tokenize alike (names, backticked names, strings, numbers,
symbols; ``//`` and ``/* */`` comments dropped), so one tokenizer serves both::

    tokens("g.V().hasLabel('Port')")[4]   # Token(kind="string", value="Port", at=(1, 16))
"""

import bisect
import re
from dataclasses import dataclass, field
from typing import Any

from invana.backend.ontology.queryplan.ir import Filter, PlanIssue, QueryPlan, Start, Step

_TOKEN = re.compile(
    r"""(?P<space>\s+|//[^\n]*|/\*.*?\*/)
    |(?P<name>[^\W\d]\w*)
    |(?P<quoted>`(?:[^`]|``)*`)
    |(?P<string>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")
    |(?P<number>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
    |(?P<symbol><>|<=|>=|=~|\.\.|[()\[\]{}:,.\-<>=*|;+/%^!$&])""",
    re.VERBOSE | re.DOTALL,
)
_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
MAX_STEPS = 3
MAX_LIMIT = 200

type Position = tuple[int, int]  # line, column; both 1-based


@dataclass(frozen=True)
class Token:
    """One token: ``name``, ``quoted`` (a backticked name), ``string``, ``number``, ``symbol`` or ``end``."""

    kind: str
    text: str
    value: Any
    at: Position


@dataclass
class Returned:
    """A property the text returns, checked against its type: on the plan's ``node`` (0 is the start)."""

    node: int
    property: str
    at: Position


@dataclass
class TextPlan:
    """What the text read into: the plan by names (``None`` when it has no start), its source map, and issues."""

    plan: QueryPlan | None
    at: dict[str, Position] = field(default_factory=dict)  # plan path (start, steps[0].to, …) → where it was written
    returns: list[Returned] = field(default_factory=list)
    issues: list[PlanIssue] = field(default_factory=list)


class Syntax(Exception):
    """Text that does not read; the reading stops at ``token``."""

    def __init__(self, token: Token, message: str) -> None:
        super().__init__(message)
        self.token = token
        self.message = message


def tokens(text: str) -> list[Token]:
    """The tokens of ``text``, comments dropped; ``Syntax`` at text neither language reads."""
    starts = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]

    def at(i: int) -> Position:
        line = bisect.bisect_right(starts, i)
        return line, i - starts[line - 1] + 1

    found: list[Token] = []
    i = 0
    while i < len(text):
        m = _TOKEN.match(text, i)
        if m is None:
            c = text[i]
            unclosed = {"'": "A string", '"': "A string", "`": "A backticked name", "/": "A comment"}.get(c)
            message = f"{unclosed} is not closed." if unclosed else f"Unexpected character {c!r}."
            raise Syntax(Token("symbol", c, None, at(i)), message)
        kind, word = m.lastgroup or "", m.group()
        if kind in {"name", "symbol"}:
            found.append(Token(kind, word, word, at(i)))
        elif kind == "quoted":
            found.append(Token(kind, word, word[1:-1].replace("``", "`"), at(i)))
        elif kind == "string":
            value = _ESCAPE.sub(lambda e: {"n": "\n", "t": "\t"}.get(e.group(1), e.group(1)), word[1:-1])
            found.append(Token(kind, word, value, at(i)))
        elif kind == "number":
            found.append(Token(kind, word, float(word) if set(word) & set(".eE") else int(word), at(i)))
        i = m.end()
    found.append(Token("end", "", None, at(len(text))))
    return found


def syntax_issue(error: Syntax) -> PlanIssue:
    """``error`` as the one ``plan.syntax`` issue of a text."""
    line, column = error.token.at
    return PlanIssue(code="plan.syntax", where="text", message=error.message, line=line, column=column)


@dataclass
class Node:
    """A node of the path as written: its type (``None`` when not named), where, and its filters."""

    type: str | None
    at: Position
    where: list[tuple[Filter, Position]] = field(default_factory=list)


@dataclass
class Hop:
    """A step as written: its edge type or stitch (``None`` when not named), direction, where, and its filters."""

    via: str | None
    direction: str
    at: Position
    where: list[tuple[Filter, Position]] = field(default_factory=list)


SKIP = object()  # a value the reader refused, already reported


class Reader:
    """A reader over tokens, building the path both languages read into a plan."""

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.i = 0
        self.issues: list[PlanIssue] = []
        self.nodes: list[Node] = []
        self.hops: list[Hop] = []
        self.returns: list[Returned] = []
        self.limit: tuple[int, Position] | None = None

    # ── tokens ──

    def peek(self, ahead: int = 0) -> Token:
        return self.tokens[min(self.i + ahead, len(self.tokens) - 1)]

    def next(self) -> Token:
        token = self.peek()
        self.i = min(self.i + 1, len(self.tokens) - 1)
        return token

    def word(self, ahead: int = 0) -> str | None:
        token = self.peek(ahead)
        return token.text.upper() if token.kind == "name" else None

    def at_symbol(self, *symbols: str, ahead: int = 0) -> bool:
        token = self.peek(ahead)
        return token.kind == "symbol" and token.text in symbols

    def expect(self, symbol: str) -> Token:
        if not self.at_symbol(symbol):
            token = self.peek()
            raise Syntax(token, f"Expected {symbol} but found {token.text or 'the end'}.")
        return self.next()

    def name(self, what: str) -> Token:
        if self.peek().kind not in ("name", "quoted"):
            token = self.peek()
            raise Syntax(token, f"Expected {what} but found {token.text or 'the end'}.")
        return self.next()

    def unsupported(self, token: Token, message: str) -> None:
        line, column = token.at
        self.issues.append(PlanIssue(code="plan.unsupported", where="text", message=message, line=line, column=column))

    def skip_balanced(self) -> None:
        """Skip one bracketed group, or one token if it opens none."""
        pairs = {"(": ")", "[": "]", "{": "}"}
        if not self.at_symbol(*pairs):
            self.next()
            return
        stack = [pairs[self.next().text]]
        while stack and self.peek().kind != "end":
            token = self.next()
            if token.kind == "symbol" and token.text in pairs:
                stack.append(pairs[token.text])
            elif token.kind == "symbol" and token.text == stack[-1]:
                stack.pop()

    def skip_until(self, *, words: set[str], symbols: tuple[str, ...] = ()) -> None:
        """Skip to the next of ``words`` or ``symbols`` outside brackets, or the end."""
        while self.peek().kind != "end" and self.word() not in words and not self.at_symbol(*symbols, ";"):
            self.skip_balanced()

    # ── the plan ──

    def plan(self) -> TextPlan:
        """The plan up to the first step it cannot hold; ``None`` when the start has no type."""
        read = TextPlan(plan=None, issues=self.issues)
        if not self.nodes or self.nodes[0].type is None:
            return read
        start = self.nodes[0]
        read.at["start"] = start.at
        plan = QueryPlan(start=Start(type=start.type, where=self.filters(start.where, "start.where", read)))
        for i, (hop, node) in enumerate(zip(self.hops[:MAX_STEPS], self.nodes[1:], strict=False)):
            if hop.via is None or node.type is None:
                break
            at = f"steps[{i}]"
            read.at[at], read.at[f"{at}.to"] = hop.at, node.at
            step = Step(
                via=hop.via,
                direction=hop.direction,
                to=node.type,
                where=self.filters(node.where, f"{at}.where", read),
                edge_where=self.filters(hop.where, f"{at}.edge_where", read),
            )
            plan.steps.append(step)
        if self.limit is not None:
            plan.limit, read.at["limit"] = self.limit
        read.plan = plan
        read.returns = [r for r in self.returns if r.node <= len(plan.steps)]
        return read

    @staticmethod
    def filters(written: list[tuple[Filter, Position]], at: str, read: TextPlan) -> list[Filter]:
        """The filters as written, each mapped to where: ``at[0]``, ``at[1]`` …"""
        for j, (_, where) in enumerate(written):
            read.at[f"{at}[{j}]"] = where
        return [f for f, _ in written]
