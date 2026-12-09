"""Typed Cypher, read into a QueryPlan by names, with a map from each part back to where it was written.

``read_cypher`` reads the subset of Cypher a QueryPlan can say: one ``MATCH`` of a
typed node and up to three typed hops, inline ``{property: value}`` maps on a node
or a relationship, ``WHERE`` comparisons joined by ``AND`` (on a relationship's
variable, its step's ``edge_where``), a ``RETURN`` of nodes or their
properties, and ``LIMIT``. Text that reads as Cypher but says more is
``plan.unsupported``; text that does not read is ``plan.syntax``. The reader
keeps going after an unsupported part, so every one is named at once. Names stay
as typed (``Port`` or ``Ports.Port``); ``parse_text`` resolves them in a World::

    read = read_cypher("MATCH (a:Port {code: 'JFK'})<-[:ROUTE]-(b:Port)\\nRETURN a, b")
    read.plan.start.type      # "Port"
    read.plan.steps[0].via    # "ROUTE", direction "in"
    read.at["steps[0]"]       # (1, 33): the line and column ROUTE was written at
"""

from typing import Any

from invana.backend.ontology.queryplan.ir import Filter
from invana.backend.ontology.queryplan.text.base import (
    MAX_LIMIT,
    MAX_STEPS,
    SKIP,
    Hop,
    Node,
    Position,
    Reader,
    Returned,
    Syntax,
    TextPlan,
    Token,
    syntax_issue,
    tokens,
)

CLAUSES = {
    "MATCH", "OPTIONAL", "WHERE", "WITH", "UNWIND", "UNION", "RETURN", "ORDER", "SKIP", "LIMIT", "CALL",
    "CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "FOREACH", "LOAD", "USE",
}  # fmt: skip
WRITES = {"CREATE", "MERGE", "SET", "DELETE", "DETACH", "REMOVE", "FOREACH", "LOAD"}
COMPARISONS = {"=": "eq", "<>": "ne", "<": "lt", "<=": "lte", ">": "gt", ">=": "gte"}


class _Reader(Reader):
    def __init__(self, found: list[Token]) -> None:
        super().__init__(found)
        self.names: dict[str, tuple[str, int]] = {}  # variable → ("node" | "edge" | "path", index)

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
                raise Syntax(token, f"Unexpected {token.text}.")
        if stage < 3 and not self.issues:
            what = "MATCH" if stage == 0 else "RETURN"
            raise Syntax(self.peek(), f"Expected {what} but found the end.")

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
        node = Node(type=None, at=opened.at)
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
        hop = Hop(via=None, direction="both", at=first.at)
        if self.at_symbol("-", "->", ">"):
            self.unsupported(first, "Every relationship in a plan names its type, as -[:ROUTE]->.")
            self.next()
        else:
            self.relationship(hop, first)
        right = self.at_symbol(">")
        if right:
            self.next()
        if left and right:
            raise Syntax(first, "A relationship points one way, or neither.")
        hop.direction = "in" if left else "out" if right else "both"
        if len(self.hops) == MAX_STEPS:
            self.unsupported(first, f"A plan takes up to {MAX_STEPS} steps.")
        self.hops.append(hop)

    def relationship(self, hop: Hop, first: Token) -> None:
        """``[r:TYPE {…}]-``: the hop's edge type, its inline filters, and its variable."""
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
            for prop, value, at in self.properties():
                hop.where.append((Filter(property=prop, op="eq", value=value), at))
        self.expect("]")
        self.expect("-")
        if variable:
            self.names[variable] = ("edge", len(self.hops))

    def properties(self) -> list[tuple[str, Any, Position]]:
        self.expect("{")
        found = []
        while not self.at_symbol("}"):
            key = self.name("a property")
            self.expect(":")
            value = self.literal()
            if value is not SKIP:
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
        return SKIP if SKIP in items else items

    def refused_value(self) -> object:
        """A value Cypher reads but a filter cannot take, reported and skipped; else ``Syntax``."""
        token = self.peek()
        if self.word() == "NULL":
            message = "null is not a value a filter takes; IS NULL is not supported."
        elif self.at_symbol("$"):
            message = "$params are not supported: write the value."
        elif token.kind == "name" and self.at_symbol("(", ahead=1):
            message = f"A function ({token.text}) is not supported."
        else:
            raise Syntax(token, f"Expected a value but found {token.text or 'the end'}.")
        self.unsupported(token, message)
        self.next()
        if token.text == "$" and self.peek().kind in ("name", "number"):
            self.next()
        elif self.at_symbol("("):
            self.skip_balanced()
        return SKIP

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
        if kind not in ("node", "edge"):
            raise Syntax(token, f"{variable} is not a node or relationship in the MATCH.")
        op_token = self.peek()
        op = COMPARISONS.get(op_token.text) if op_token.kind == "symbol" else None
        op = op or {"IN": "in", "CONTAINS": "contains"}.get(self.word() or "")
        if op is None:
            if self.word() in ("IS", "STARTS", "ENDS") or self.at_symbol("=~"):
                self.unsupported(op_token, f"{op_token.text} is not supported: a filter compares with = <> < <= > >= "
                                 "IN or CONTAINS.")  # fmt: skip
                self.skip_condition()
                return
            raise Syntax(op_token, f"Expected a comparison but found {op_token.text or 'the end'}.")
        self.next()
        if self.peek().kind == "name" and self.at_symbol(".", ahead=1):
            self.unsupported(self.peek(), "A plan compares a property with a value, not with another property.")
            self.skip_condition()
            return
        value = self.literal()
        if value is not SKIP:
            on = self.nodes[index] if kind == "node" else self.hops[index]
            on.where.append((Filter(property=prop.value, op=op, value=value), token.at))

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
                    raise Syntax(token, f"{variable} is not in the MATCH.")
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
            raise Syntax(token if token.kind != "end" else keyword, "LIMIT takes a whole number.")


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
        reader = _Reader(tokens(text))
        reader.read()
    except Syntax as error:
        return TextPlan(plan=None, issues=[syntax_issue(error)])
    return reader.plan()
