"""Typed Cypher, read into a QueryPlan by names, with a map from each part back to where it was written.

``read_cypher`` reads the subset of Cypher a QueryPlan can say: one ``MATCH`` of a
typed node and up to three typed hops, inline ``{property: value}`` maps,
``WHERE`` comparisons joined by ``AND``, a ``RETURN`` of nodes or their
properties, and ``LIMIT``. Text that reads as Cypher but says more is
``plan.unsupported``; text that does not read is ``plan.syntax``. The reader
keeps going after an unsupported part, so every one is named at once. Names stay
as typed (``Port`` or ``Ports.Port``); ``parse_text`` resolves them in a World::

    read = read_cypher("MATCH (a:Port {code: 'JFK'})<-[:ROUTE]-(b:Port)\\nRETURN a, b")
    read.plan.start.type      # "Port"
    read.plan.steps[0].via    # "ROUTE", direction "in"
    read.at["steps[0]"]       # (1, 33): the line and column ROUTE was written at
"""

import bisect
import re
from dataclasses import dataclass, field
from typing import Any

from invana.backend.ontology.queryplan.ir import Filter, PlanIssue, QueryPlan, Start, Step

CLAUSES = {
    "MATCH", "OPTIONAL", "WHERE", "WITH", "UNWIND", "UNION", "RETURN", "ORDER", "SKIP", "LIMIT", "CALL",
    "CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "FOREACH", "LOAD", "USE",
}  # fmt: skip
WRITES = {"CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "FOREACH", "LOAD"}
COMPARISONS = {"=": "eq", "<>": "ne", "<": "lt", "<=": "lte", ">": "gt", ">=": "gte"}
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
    """A property the text returns, checked against guardrails: on the plan's ``node`` (0 is the start)."""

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


class _Syntax(Exception):
    def __init__(self, token: Token, message: str) -> None:
        super().__init__(message)
        self.token = token
        self.message = message


def _tokens(text: str) -> list[Token]:
    """The tokens of ``text``, comments dropped; ``_Syntax`` at text Cypher cannot read."""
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
            raise _Syntax(Token("symbol", c, None, at(i)), message)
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


@dataclass
class _Node:
    type: str | None
    at: Position
    where: list[tuple[Filter, Position]] = field(default_factory=list)


@dataclass
class _Hop:
    via: str | None
    direction: str
    at: Position


_SKIP = object()  # a value the reader refused, already reported


class _Reader:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.i = 0
        self.issues: list[PlanIssue] = []
        self.nodes: list[_Node] = []
        self.hops: list[_Hop] = []
        self.names: dict[str, tuple[str, int]] = {}  # variable → ("node" | "edge" | "path", index)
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
            raise _Syntax(token, f"Expected {symbol} but found {token.text or 'the end'}.")
        return self.next()

    def name(self, what: str) -> Token:
        if self.peek().kind not in ("name", "quoted"):
            token = self.peek()
            raise _Syntax(token, f"Expected {what} but found {token.text or 'the end'}.")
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

    # ── clauses ──

    def read(self) -> None:
        stage = 0  # 1 MATCH · 2 WHERE · 3 RETURN · 4 ORDER BY, SKIP · 5 LIMIT
        while self.peek().kind != "end":
            token, word = self.peek(), self.word()
            if self.at_symbol(";"):
                self.next()
                if self.peek().kind != "end":
                    self.unsupported(self.peek(), "A plan is one statement; the text after ; is not read.")
                    return
            elif word == "MATCH" and stage == 0:
                self.match()
                stage = 1
            elif word == "WHERE" and stage == 1:
                self.where()
                stage = 2
            elif word == "RETURN" and stage in (1, 2):
                self.return_()
                stage = 3
            elif word in ("ORDER", "SKIP") and stage in (3, 4):
                what = "ORDER BY" if word == "ORDER" else "SKIP"
                self.unsupported(token, f"{what} is not supported: a plan returns up to LIMIT paths, in no order.")
                self.skip_clause()
                stage = 4
            elif word == "LIMIT" and stage in (3, 4):
                self.limit_()
                stage = 5
            elif word in CLAUSES:
                self.unsupported(token, _clause_message(word, stage))
                self.skip_clause()
            else:
                raise _Syntax(token, f"Unexpected {token.text}.")
        if stage < 3 and not self.issues:
            what = "MATCH" if stage == 0 else "RETURN"
            raise _Syntax(self.peek(), f"Expected {what} but found the end.")

    def skip_clause(self) -> None:
        self.next()
        while self.word() in CLAUSES and self.word() not in ("RETURN", "WHERE"):
            self.next()  # OPTIONAL MATCH, DETACH DELETE, ORDER BY
        self.skip_until(words=CLAUSES)

    def match(self) -> None:
        self.next()
        if self.peek().kind == "name" and self.at_symbol("=", ahead=1):
            self.names[self.next().text] = ("path", 0)
            self.next()
        self.node()
        while self.at_symbol("-", "<"):
            self.hop()
            self.node()
        if self.at_symbol(","):
            self.unsupported(self.peek(), "A plan is one path: a second pattern after , is not supported.")
            self.skip_until(words=CLAUSES)

    def node(self) -> None:
        opened = self.expect("(")
        variable = self.next().text if self.peek().kind == "name" and self.word() != "WHERE" else None
        node = _Node(type=None, at=opened.at)
        if self.at_symbol(":"):
            self.next()
            label = self.name("a node type")
            node.type, node.at = label.value, label.at
            while self.at_symbol(":", "|", "&"):
                self.unsupported(self.next(), "A node has one type in a plan.")
                self.name("a node type")
        if self.at_symbol("{"):
            for prop, value, at in self.properties():
                node.where.append((Filter(property=prop, op="eq", value=value), at))
        if self.word() == "WHERE":
            self.unsupported(self.peek(), "A WHERE inside a node is not supported; write it after the pattern.")
            self.skip_until(words=set(), symbols=(")",))
        self.expect(")")
        if variable in self.names:
            self.unsupported(opened, f"A plan does not return to {variable}; each node in the path is new.")
        elif node.type is None:
            self.unsupported(opened, "Every node in a plan names its type, as (a:Port).")
        if variable and variable not in self.names:
            self.names[variable] = ("node", len(self.nodes))
        self.nodes.append(node)

    def hop(self) -> None:
        first = self.peek()
        left = self.at_symbol("<")
        if left:
            self.next()
        self.expect("-")
        hop = _Hop(via=None, direction="both", at=first.at)
        if self.at_symbol("-", "->", ">"):
            self.unsupported(first, "Every relationship in a plan names its type, as -[:ROUTE]->.")
            self.next()
        else:
            self.expect("[")
            variable = self.next().text if self.peek().kind == "name" else None
            if self.at_symbol(":"):
                self.next()
                edge = self.name("an edge type")
                hop.via, hop.at = edge.value, edge.at
                while self.at_symbol("|"):
                    self.unsupported(self.next(), "A step goes along one edge type.")
                    self.name("an edge type")
            else:
                self.unsupported(first, "Every relationship in a plan names its type, as -[:ROUTE]->.")
            if self.at_symbol("*"):
                self.unsupported(self.peek(), "A variable-length relationship is not supported; write each step.")
                self.skip_until(words=set(), symbols=("]", "{"))
            if self.at_symbol("{"):
                self.unsupported(self.peek(), "A plan does not filter on an edge's properties.")
                self.skip_balanced()
            self.expect("]")
            self.expect("-")
            if variable:
                self.names[variable] = ("edge", len(self.hops))
        right = self.at_symbol(">")
        if right:
            self.next()
        if left and right:
            raise _Syntax(first, "A relationship points one way, or neither.")
        hop.direction = "in" if left else "out" if right else "both"
        if len(self.hops) == MAX_STEPS:
            self.unsupported(first, f"A plan takes up to {MAX_STEPS} steps.")
        self.hops.append(hop)

    def properties(self) -> list[tuple[str, Any, Position]]:
        self.expect("{")
        found = []
        while not self.at_symbol("}"):
            key = self.name("a property")
            self.expect(":")
            value = self.literal()
            if value is not _SKIP:
                found.append((key.value, value, key.at))
            if not self.at_symbol(","):
                break
            self.next()
        self.expect("}")
        return found

    def literal(self) -> Any:
        token = self.peek()
        if token.kind in ("string", "number"):
            return self.next().value
        if self.at_symbol("-") and self.peek(1).kind == "number":
            self.next()
            return -self.next().value
        if self.word() in ("TRUE", "FALSE"):
            return self.next().text.upper() == "TRUE"
        if self.at_symbol("["):
            return self.list_()
        return self.refused_value()

    def list_(self) -> Any:
        self.expect("[")
        items = []
        while not self.at_symbol("]"):
            items.append(self.literal())
            if not self.at_symbol(","):
                break
            self.next()
        self.expect("]")
        return _SKIP if _SKIP in items else items

    def refused_value(self) -> object:
        """A value Cypher reads but a filter cannot take, reported and skipped; else ``_Syntax``."""
        token = self.peek()
        if self.word() == "NULL":
            message = "null is not a value a filter takes; IS NULL is not supported."
        elif self.at_symbol("$"):
            message = "$params are not supported: write the value."
        elif token.kind == "name" and self.at_symbol("(", ahead=1):
            message = f"A function ({token.text}) is not supported."
        else:
            raise _Syntax(token, f"Expected a value but found {token.text or 'the end'}.")
        self.unsupported(token, message)
        self.next()
        if token.text == "$" and self.peek().kind in ("name", "number"):
            self.next()
        elif self.at_symbol("("):
            self.skip_balanced()
        return _SKIP

    def where(self) -> None:
        self.next()
        self.condition()
        while self.word() in ("AND", "OR", "XOR"):
            joined = self.next()
            if joined.text.upper() != "AND":
                self.unsupported(joined, f"{joined.text.upper()} is not supported: a plan's filters all hold (AND).")
            self.condition()

    def skip_condition(self) -> None:
        self.skip_until(words=CLAUSES | {"AND", "OR", "XOR"})

    def condition(self) -> None:
        token = self.peek()
        if self.word() == "NOT" or self.at_symbol("("):
            what = "NOT" if self.word() == "NOT" else "A bracketed condition"
            self.unsupported(token, f"{what} is not supported: write each filter, joined by AND.")
            self.skip_condition()
            return
        if token.kind == "name" and self.at_symbol("(", ahead=1):
            self.unsupported(token, f"A function ({token.text}) is not supported.")
            self.skip_condition()
            return
        if token.kind != "name" or not self.at_symbol(".", ahead=1):
            self.unsupported(token, "A filter reads variable.property, then a comparison, then a value.")
            self.skip_condition()
            return
        variable = self.next().text
        self.next()
        prop = self.name("a property")
        kind, index = self.names.get(variable, ("", 0))
        if kind == "edge":
            self.unsupported(token, "A plan does not filter on an edge's properties.")
            self.skip_condition()
            return
        if kind != "node":
            raise _Syntax(token, f"{variable} is not a node in the MATCH.")
        op_token = self.peek()
        op = COMPARISONS.get(op_token.text) if op_token.kind == "symbol" else None
        op = op or {"IN": "in", "CONTAINS": "contains"}.get(self.word() or "")
        if op is None:
            if self.word() in ("IS", "STARTS", "ENDS") or self.at_symbol("=~"):
                self.unsupported(op_token, f"{op_token.text} is not supported: a filter compares with = <> < <= > >= "
                                 "IN or CONTAINS.")  # fmt: skip
                self.skip_condition()
                return
            raise _Syntax(op_token, f"Expected a comparison but found {op_token.text or 'the end'}.")
        self.next()
        if self.peek().kind == "name" and self.at_symbol(".", ahead=1):
            self.unsupported(self.peek(), "A plan compares a property with a value, not with another property.")
            self.skip_condition()
            return
        value = self.literal()
        if value is not _SKIP:
            self.nodes[index].where.append((Filter(property=prop.value, op=op, value=value), token.at))

    def return_(self) -> None:
        self.next()
        if self.word() == "DISTINCT":
            self.unsupported(self.next(), "DISTINCT is not supported: a plan returns whole paths.")
        while True:
            token = self.peek()
            if self.at_symbol("*"):
                self.next()
            elif token.kind == "name" and self.at_symbol("(", ahead=1):
                self.unsupported(token, f"{token.text} is not supported: a plan returns whole paths, not aggregates.")
                self.next()
                self.skip_balanced()
            elif token.kind == "name" and self.word() not in CLAUSES:
                variable = self.next().text
                if variable not in self.names:
                    raise _Syntax(token, f"{variable} is not in the MATCH.")
                if self.at_symbol("."):
                    self.next()
                    prop = self.name("a property")
                    kind, index = self.names[variable]
                    if kind == "node":
                        self.returns.append(Returned(node=index, property=prop.value, at=prop.at))
            else:
                self.unsupported(token, "A plan returns nodes, edges and their properties.")
                self.skip_until(words=CLAUSES, symbols=(",",))
            if self.word() == "AS":
                self.next()
                self.name("a name")
            if not self.at_symbol(","):
                return
            self.next()

    def limit_(self) -> None:
        keyword = self.next()
        token = self.peek()
        if token.kind == "number" and isinstance(token.value, int):
            self.next()
            if 1 <= token.value <= MAX_LIMIT:
                self.limit = (token.value, token.at)
            else:
                self.unsupported(token, f"LIMIT takes 1 to {MAX_LIMIT}.")
        elif self.at_symbol("$"):
            self.literal()
        else:
            raise _Syntax(token if token.kind != "end" else keyword, "LIMIT takes a whole number.")

    # ── the plan ──

    def plan(self) -> TextPlan:
        """The plan up to the first step it cannot hold; ``None`` when the start has no type."""
        read = TextPlan(plan=None, issues=self.issues)
        if not self.nodes or self.nodes[0].type is None:
            return read
        start = self.nodes[0]
        read.at["start"] = start.at
        plan = QueryPlan(start=Start(type=start.type, where=self.filters(start, "start", read)))
        for i, (hop, node) in enumerate(zip(self.hops[:MAX_STEPS], self.nodes[1:], strict=False)):
            if hop.via is None or node.type is None:
                break
            at = f"steps[{i}]"
            read.at[at], read.at[f"{at}.to"] = hop.at, node.at
            step = Step(via=hop.via, direction=hop.direction, to=node.type, where=self.filters(node, at, read))
            plan.steps.append(step)
        if self.limit is not None:
            plan.limit, read.at["limit"] = self.limit
        read.plan = plan
        read.returns = [r for r in self.returns if r.node <= len(plan.steps)]
        return read

    @staticmethod
    def filters(node: _Node, at: str, read: TextPlan) -> list[Filter]:
        for j, (_, where) in enumerate(node.where):
            read.at[f"{at}.where[{j}]"] = where
        return [f for f, _ in node.where]


def _clause_message(word: str, stage: int) -> str:
    if word in WRITES or word == "CALL":
        return f"{word} is not supported: Explore reads, and a plan never writes or calls a procedure."
    if word in ("MATCH", "OPTIONAL") and stage > 0:
        return "A plan is one MATCH; a second MATCH or OPTIONAL MATCH is not supported."
    if stage == 0:
        return f"{word} is not supported here: a plan starts with MATCH."
    return f"{word} is not supported: a plan is MATCH, WHERE, RETURN and LIMIT."


def read_cypher(text: str) -> TextPlan:
    """``text`` read into a plan by names and its source map; a syntax error stops the reading with one issue."""
    try:
        reader = _Reader(_tokens(text))
        reader.read()
    except _Syntax as error:
        line, column = error.token.at
        issue = PlanIssue(code="plan.syntax", where="text", message=error.message, line=line, column=column)
        return TextPlan(plan=None, issues=[issue])
    return reader.plan()
