"""Typed Gremlin, read into a QueryPlan by names, with a map from each part back to where it was written.

``read_gremlin`` reads the traversal a QueryPlan can say: ``g.V().hasLabel(…)``,
``has`` filters with ``eq neq lt lte gt gte within containing``, up to three
``out`` · ``in`` · ``both`` steps, each optionally typed with ``hasLabel``,
``limit``, and ``toList`` · ``path`` · ``valueMap`` at the end. Any other step
is ``plan.unsupported`` on its line, all at once; text that does not read is
``plan.syntax``. A step without ``hasLabel`` has an empty ``to``, which
``parse_text`` fills from the edge type's other end::

    read = read_gremlin("g.V().hasLabel('Port').has('code', 'JFK')\\n  .in('ROUTE').path()")
    read.plan.steps[0]        # Step(via="ROUTE", direction="in", to="")
    read.at["steps[0]"]       # (2, 7)
"""

from typing import Any

from invana.backend.ontology.queryplan.ir import Filter
from invana.backend.ontology.queryplan.text.base import (
    MAX_LIMIT,
    MAX_STEPS,
    SKIP,
    Hop,
    Node,
    Reader,
    Returned,
    Syntax,
    TextPlan,
    Token,
    syntax_issue,
    tokens,
)

PREDICATES = {
    "eq": "eq", "neq": "ne", "lt": "lt", "lte": "lte", "gt": "gt", "gte": "gte",
    "within": "in", "containing": "contains",
}  # fmt: skip
STEPS = {"out": "out", "in": "in", "both": "both"}
ENDS = {"toList", "path", "valueMap"}
WRITES = {"addV", "addE", "drop", "property", "mergeV", "mergeE", "sideEffect", "inject", "io", "call"}


class _Reader(Reader):
    def __init__(self, found: list[Token]) -> None:
        super().__init__(found)
        self.ended: Token | None = None  # the toList, path or valueMap that ends the traversal

    def read(self) -> None:
        source = self.name("g")
        if source.text != "g":
            raise Syntax(source, "A traversal starts with g.V().")
        self.expect(".")
        start = self.name("V")
        refused = start.text != "V" or bool(self.args())
        if start.text != "V":
            self.unsupported(start, _step_message(start.text))
        elif refused:
            self.unsupported(start, "g.V() takes no ids: a plan starts at a type, as g.V().hasLabel('Port').")
        self.nodes.append(Node(type=None, at=start.at))
        while self.at_symbol("."):
            self.next()
            self.step(self.name("a step"))
        if self.at_symbol(";"):
            self.next()
        if self.peek().kind != "end":
            raise Syntax(self.peek(), f"Unexpected {self.peek().text}.")
        if not refused and self.nodes[0].type is None:
            self.unsupported(start, "A plan starts at a type: add .hasLabel('Port') after g.V().")
        if self.nodes[0].type is None:
            self.nodes.clear()  # no start, so no plan

    def args(self) -> list[tuple[Any, Token]]:
        """The arguments of a step, each with its first token; a refused one is reported and kept as ``SKIP``."""
        self.expect("(")
        found = []
        while not self.at_symbol(")"):
            first = self.peek()
            found.append((self.value(), first))
            if not self.at_symbol(","):
                break
            self.next()
        self.expect(")")
        return found

    def read_args(self) -> list[tuple[Any, Token]] | None:
        """``args()``, or ``None`` when one was refused, so the step adds nothing and no second issue."""
        found = self.args()
        return None if any(v is SKIP for v, _ in found) else found

    def value(self) -> Any:
        token = self.peek()
        if token.kind in ("string", "number"):
            return self.next().value
        if self.at_symbol("-") and self.peek(1).kind == "number":
            self.next()
            return -self.next().value
        if token.kind == "name" and token.text in ("true", "false"):
            return self.next().text == "true"
        if self.at_symbol("["):
            self.next()
            items = []
            while not self.at_symbol("]"):
                items.append(self.value())
                if not self.at_symbol(","):
                    break
                self.next()
            self.expect("]")
            return SKIP if SKIP in items else items
        if token.kind == "name":
            return self.predicate()
        if self.at_symbol("{"):
            self.unsupported(token, "A lambda is not supported.")
            self.skip_balanced()
            return SKIP
        raise Syntax(token, f"Expected a value but found {token.text or 'the end'}.")

    def predicate(self) -> Any:
        """``gt(2)``, ``P.gt(2)``, ``within('a', 'b')`` as ``(op, value)``; a variable or another call is refused."""
        token = self.next()
        if token.text in ("P", "TextP") and self.at_symbol("."):
            self.next()
            token = self.name("a predicate")
        if not self.at_symbol("("):
            self.unsupported(token, f"A variable ({token.text}) is not supported: write the value.")
            return SKIP
        read = self.read_args()
        if read is None:
            return SKIP
        args = [v for v, _ in read]
        if token.text not in PREDICATES:
            self.unsupported(token, f"{token.text}() is not supported: a filter takes {', '.join(PREDICATES)}.")
            return SKIP
        if token.text == "within":
            return ("in", args[0] if len(args) == 1 and isinstance(args[0], list) else args)
        if len(args) != 1:
            raise Syntax(token, f"{token.text}() takes one value.")
        return (PREDICATES[token.text], args[0])

    def step(self, token: Token) -> None:
        name = token.text
        if self.ended is not None and name not in ENDS:
            self.unsupported(token, f"{name}() after {self.ended.text}() is not supported: it ends the traversal.")
            self.args()
            return
        if name == "hasLabel":
            self.has_label(token)
        elif name == "has":
            self.has(token)
        elif name in STEPS:
            self.hop(token)
        elif name == "limit":
            self.limit_(token)
        elif name in ENDS:
            self.ended = token
            properties = self.read_args() or []
            if name == "valueMap" and self.nodes:
                node = len(self.nodes) - 1
                self.returns += [Returned(node=node, property=p, at=t.at) for p, t in properties if isinstance(p, str)]
        else:
            self.unsupported(token, _step_message(name))
            self.skip_balanced()

    def has_label(self, token: Token) -> None:
        labels = self.read_args()
        if labels is None or not self.nodes:
            return
        node = self.nodes[-1]
        if len(labels) != 1 or not isinstance(labels[0][0], str):
            self.unsupported(token, "hasLabel() takes one type in a plan.")
        elif node.type:
            self.unsupported(token, "A node has one type in a plan.")
        else:
            node.type, node.at = labels[0][0], labels[0][1].at

    def has(self, token: Token) -> None:
        args = self.read_args()
        if args is None:
            return
        if len(args) != 2 or not isinstance(args[0][0], str):
            self.unsupported(token, "has() takes a property and a value or predicate, as has('code', 'JFK').")
            return
        (prop, _), (value, _) = args
        op, value = value if isinstance(value, tuple) else ("eq", value)
        if self.nodes:
            self.nodes[-1].where.append((Filter(property=prop, op=op, value=value), token.at))

    def hop(self, token: Token) -> None:
        edges = self.read_args()
        hop = Hop(via=None, direction=STEPS[token.text], at=token.at)
        if edges is None:
            pass
        elif len(edges) != 1 or not isinstance(edges[0][0], str):
            self.unsupported(token, f"{token.text}() names one edge type in a plan, as {token.text}('ROUTE').")
        else:
            hop.via, hop.at = edges[0][0], edges[0][1].at
        if len(self.hops) == MAX_STEPS:
            self.unsupported(token, f"A plan takes up to {MAX_STEPS} steps.")
        self.hops.append(hop)
        self.nodes.append(Node(type="", at=hop.at))  # "" until hasLabel names it, or parse_text infers it

    def limit_(self, token: Token) -> None:
        args = self.read_args()
        if args is None:
            return
        if len(args) == 1 and isinstance(args[0][0], int) and 1 <= args[0][0] <= MAX_LIMIT:
            self.limit = (args[0][0], args[0][1].at)
        else:
            self.unsupported(token, f"limit() takes 1 to {MAX_LIMIT}.")


def _step_message(name: str) -> str:
    if name in WRITES:
        return f"{name}() is not supported: Explore reads, and a plan never writes."
    return f"{name}() is not supported: a plan reads hasLabel, has, out, in, both and limit."


def read_gremlin(text: str) -> TextPlan:
    """``text`` read into a plan by names and its source map; a syntax error stops the reading with one issue."""
    try:
        reader = _Reader(tokens(text))
        reader.read()
    except Syntax as error:
        return TextPlan(plan=None, issues=[syntax_issue(error)])
    return reader.plan()
