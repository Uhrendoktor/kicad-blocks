"""Semantic versions and Cargo-style requirements for local and Git package manifests."""

from __future__ import annotations

import re
from typing import NamedTuple

_NUMBER = r"(?:0|[1-9][0-9]{0,19})"
_IDENTIFIERS = r"[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*"
_VERSION = re.compile(
    rf"({_NUMBER})(?:\.({_NUMBER})(?:\.({_NUMBER})"
    rf"(?:-({_IDENTIFIERS}))?(?:\+{_IDENTIFIERS})?)?)?"
)
_WILDCARD = re.compile(rf"({_NUMBER})(?:\.({_NUMBER}))?\.[*xX]")
_OPERATOR = re.compile(r"(>=|<=|[=<>~^])?\s*(\S+)")


class _Version(NamedTuple):
    numbers: tuple[int, ...]
    prerelease: tuple

    @property
    def key(self):
        # A release follows every prerelease of the same major.minor.patch.
        return self.numbers, not self.prerelease, self.prerelease


def _numbers(parts):
    numbers = tuple(int(part) for part in parts if part is not None)
    if any(n >= 2**64 for n in numbers):
        raise ValueError("Version component too large.")
    return numbers


def parse_version(text, *, partial=False):
    match = _VERSION.fullmatch(text) if isinstance(text, str) else None
    if not match or (not partial and match[3] is None):
        raise ValueError(f"Expected a semantic version such as 1.2.3, got {text!r}.")
    pre = []
    for item in match[4].split(".") if match[4] else ():
        if item.isdigit():
            if len(item) > 1 and item.startswith("0"):
                raise ValueError(f"Leading zero in prerelease version {text!r}.")
            # Numeric identifiers precede text and may have arbitrarily many digits.
            pre.append((0, len(item), item))
        else:
            pre.append((1, item))
    return _Version(_numbers(match.groups()[:3]), tuple(pre))


def parse_requirement(name, text):
    """Validate all comparators before opening a local library or fetching Git."""
    if isinstance(text, str) and text.strip() in {"*", "x", "X"}:
        return []
    clauses = []
    for part in text.split(",") if isinstance(text, str) else [""]:
        match = _OPERATOR.fullmatch(part.strip())
        if not match:
            raise ValueError(f"Invalid version requirement for {name}: {text!r}.")
        op, value = match.groups()
        wildcard = _WILDCARD.fullmatch(value)
        if wildcard and op in (None, "="):
            clauses.append(("=", _Version(_numbers(wildcard.groups()), ())))
        else:
            try:
                clauses.append((op or "^", parse_version(value, partial=True)))
            except ValueError as exc:
                raise ValueError(f"Invalid version requirement for {name}: {text!r}.") from exc
    return clauses


def _matches(current, op, requested):
    parts = requested.numbers
    if op in ("^", "~"):
        # Caret fixes through the first nonzero number. Tilde fixes at most major.minor.
        keep = min(2, len(parts)) if op == "~" else next(
            (index for index, value in enumerate(parts, 1) if value), len(parts)
        )
        return current.numbers[:keep] == parts[:keep] and current.key >= requested.key
    # Partial comparisons operate on the specified prefix, so >1.2 excludes all 1.2.x.
    actual = _Version(current.numbers[:len(parts)], current.prerelease).key
    target = requested.key
    return {"=": actual == target, ">": actual > target, "<": actual < target,
            ">=": actual >= target, "<=": actual <= target}[op]


def satisfies(version, clauses):
    current = parse_version(version)
    if current.prerelease and not any(
        req.prerelease and req.numbers == current.numbers for _, req in clauses
    ):
        return False
    return all(_matches(current, op, req) for op, req in clauses)


def check_version(name, version, requirement):
    clauses = parse_requirement(name, requirement)
    if not version:
        raise ValueError(f"{name} needs a [package] version to check {requirement}.")
    if not satisfies(version, clauses):
        raise ValueError(f"{name} {version} does not satisfy {requirement}. Select a compatible library version.")
