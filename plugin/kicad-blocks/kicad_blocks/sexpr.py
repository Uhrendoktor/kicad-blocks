"""Lossless KiCad atoms and shared tree operations for boards, sheets and libraries.

Keep numbers as text so identifiers, units and exponent notation round-trip.
KiCad strings use JSON escapes. Quoted tokens retain their source span so a
library URI can be edited without rewriting neighboring rows or comments.
"""

from __future__ import annotations

import json
from collections import deque
from typing import Any

from lark import Lark, Transformer, UnexpectedInput


class _Quoted(str):
    """Distinguish strings from bare atoms when writing a KiCad document."""

    __slots__ = ("end", "start")


class _Tree(Transformer):
    """Convert Lark tokens into expression lists and source-aware quoted atoms."""

    expr = list
    ATOM = str

    def ESCAPED_STRING(self, token):
        """Decode a quoted token and retain its original source offsets."""
        value = _Quoted(json.loads(token))
        value.start, value.end = token.start_pos, token.end_pos
        return value


_PARSER = Lark(
    r"""
    expr: "(" (expr | ATOM | ESCAPED_STRING)* ")"
    ATOM: /[^\s()";]+/
    %import common.ESCAPED_STRING
    %import common.WS
    %ignore WS
    %ignore /;[^\n]*/
    """,
    start="expr", parser="lalr", transformer=_Tree(),
)


def parse_sexpr(source: str) -> list:
    """Parse exactly one document and report source locations on malformed input."""
    try:
        return _PARSER.parse(source)
    except UnexpectedInput as exc:
        raise ValueError(f"Malformed KiCad S-expression at {exc.line}:{exc.column}.") from exc


def append_child(source: str, child: list) -> str:
    """Insert a row in a validated document, preserving even trailing comments."""
    close = deque(_PARSER.lex(source), maxlen=1).pop().start_pos
    return source[:close].rstrip() + "\n  " + _dump(child) + "\n" + source[close:]


def _dump(value: Any) -> str:
    """Serialize an expression, quoting values tagged as _Quoted."""
    if isinstance(value, list):
        return "(" + " ".join(_dump(item) for item in value) + ")"
    if isinstance(value, _Quoted):
        return json.dumps(str(value), ensure_ascii=False)
    return str(value)


def _head(node: Any) -> str | None:
    """Return an expression's leading tag, or None for other values."""
    return str(node[0]) if isinstance(node, list) and node and isinstance(node[0], str) else None


def _direct(node: list, tag: str) -> list | None:
    """Return the first immediate child expression with the requested head."""
    return next((child for child in node[1:] if _head(child) == tag), None)


def _all(node: list, tag: str) -> list[list]:
    """Return all immediate child expressions with the requested head."""
    return [child for child in node[1:] if _head(child) == tag]
