"""Read-only catalog request handlers for the KUA native bridge.

The handler deliberately returns product metadata only. It never accepts a
client-supplied path, exposes library filesystem paths, or performs a mutation.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from .native_bridge import BridgeRequestError, NativeBridgeServer
from .repository import BlockRecord, list_blocks

LibraryRootsProvider = Callable[[], Iterable[Path]]


def _text(value: object, *, maximum: int = 1024) -> str:
    if value is None:
        return ""
    return str(value).strip()[:maximum]


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _library_id(root: Path) -> str:
    """Return a stable opaque identifier without disclosing the absolute path."""
    canonical = str(root.expanduser().resolve()).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:24]


def _records(roots_provider: LibraryRootsProvider) -> list[tuple[str, str, BlockRecord]]:
    records: list[tuple[str, str, BlockRecord]] = []
    seen: set[str] = set()
    for candidate in roots_provider():
        root = Path(candidate).expanduser().resolve()
        key = str(root)
        if key in seen or not root.is_dir():
            continue
        seen.add(key)
        library_id = _library_id(root)
        library_name = root.name or "Blocks"
        for record in list_blocks(root):
            records.append((library_id, library_name, record))
    records.sort(
        key=lambda item: (
            item[2].name.casefold(),
            item[1].casefold(),
            item[0],
            _text(item[2].manifest.get("block_id")),
        )
    )
    return records


def _manifest_items(manifest: dict, key: str) -> list[dict]:
    return [item for item in _list(manifest.get(key)) if isinstance(item, dict)]


def _summary(library_id: str, library_name: str, record: BlockRecord) -> dict[str, Any]:
    manifest = record.manifest
    pins = _manifest_items(manifest, "pins")
    parameters = _manifest_items(manifest, "parameters")
    variants = _manifest_items(manifest, "variants")
    layouts = _manifest_items(manifest, "layouts")
    profiles = _manifest_items(manifest, "profiles")

    return {
        "block_id": _text(manifest.get("block_id"), maximum=128),
        "name": _text(manifest.get("name"), maximum=256),
        "description": _text(manifest.get("description"), maximum=1024),
        "slug": _text(manifest.get("slug"), maximum=128),
        "symbol_name": _text(manifest.get("symbol_name"), maximum=256),
        "library_id": library_id,
        "library_name": library_name,
        "revision": _text(manifest.get("revision"), maximum=128),
        "version": _text(manifest.get("version"), maximum=64),
        "interface_source": _text(manifest.get("interface_source"), maximum=32),
        "pin_count": len(pins),
        "parameter_count": len(parameters),
        "variant_count": len(variants),
        "layout_count": len(layouts),
        "profile_count": len(profiles),
        "variant_values": [_text(item.get("value"), maximum=128) for item in variants],
        "layout_names": [
            _text(item.get("name") or item.get("id"), maximum=128)
            for item in layouts
        ],
    }


def _searchable_text(summary: dict[str, Any], manifest: dict) -> str:
    parts = [
        summary["name"],
        summary["description"],
        summary["slug"],
        summary["symbol_name"],
        summary["library_name"],
    ]
    for item in _manifest_items(manifest, "pins"):
        parts.extend((_text(item.get("name")), _text(item.get("electrical_type"))))
    for item in _manifest_items(manifest, "parameters"):
        parts.extend((_text(item.get("name")), _text(item.get("type"))))
    for item in _manifest_items(manifest, "variants"):
        parts.append(_text(item.get("value")))
    for item in _manifest_items(manifest, "layouts"):
        parts.extend((_text(item.get("id")), _text(item.get("name"))))
    for item in _manifest_items(manifest, "profiles"):
        parts.extend((_text(item.get("id")), _text(item.get("name"))))
    tags = manifest.get("tags")
    if isinstance(tags, list):
        parts.extend(_text(tag, maximum=128) for tag in tags)
    return " ".join(part for part in parts if part).casefold()


def _details(library_id: str, library_name: str, record: BlockRecord) -> dict[str, Any]:
    manifest = record.manifest
    summary = _summary(library_id, library_name, record)
    layouts = _manifest_items(manifest, "layouts")
    default_layout = _text(manifest.get("default_layout"), maximum=128)
    return {
        **summary,
        "reference_prefix": _text(manifest.get("reference_prefix"), maximum=16),
        "default_variant": _text(manifest.get("default_variant"), maximum=128),
        "default_layout": default_layout,
        "pins": [
            {
                "name": _text(item.get("name"), maximum=128),
                "number": _text(item.get("number"), maximum=32),
                "electrical_type": _text(item.get("electrical_type") or "passive", maximum=32),
            }
            for item in _manifest_items(manifest, "pins")
        ],
        "parameters": [
            {
                "name": _text(item.get("name"), maximum=128),
                "type": _text(item.get("type"), maximum=32),
                "default": _text(item.get("default"), maximum=512),
                "description": _text(item.get("description"), maximum=512),
            }
            for item in _manifest_items(manifest, "parameters")
        ],
        "variants": [
            {
                "value": _text(item.get("value"), maximum=128),
                "layout_id": _text(item.get("layout_id"), maximum=128),
            }
            for item in _manifest_items(manifest, "variants")
        ],
        "layouts": [
            {
                "id": _text(item.get("id"), maximum=128),
                "name": _text(item.get("name"), maximum=128),
                "is_default": _text(item.get("id"), maximum=128).casefold() == default_layout.casefold(),
            }
            for item in layouts
        ],
        "profiles": [
            {
                "id": _text(item.get("id"), maximum=128),
                "name": _text(item.get("name"), maximum=128),
                "variant": _text(item.get("variant"), maximum=128),
                "layout_id": _text(item.get("layout_id"), maximum=128),
            }
            for item in _manifest_items(manifest, "profiles")
        ],
    }


def register_catalog_handlers(
    server: NativeBridgeServer,
    *,
    library_roots_provider: LibraryRootsProvider,
) -> None:
    """Register \`catalog.search\` and \`catalog.get\` on a not-yet-started bridge.

    The provider is intentionally injected so the caller controls the exact
    registered roots. Handlers never use a filesystem path from request data.
    """
    if not callable(library_roots_provider):
        raise TypeError("library_roots_provider must be callable")

    def search(params: dict[str, Any], _context) -> dict[str, Any]:
        query = params.get("query", "")
        if not isinstance(query, str) or len(query) > 256:
            raise BridgeRequestError("invalid_query", "query must be a string of at most 256 characters")

        limit = params.get("limit", 40)
        offset = params.get("offset", 0)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise BridgeRequestError("invalid_limit", "limit must be an integer between 1 and 100")
        if type(offset) is not int or not 0 <= offset <= 100_000:
            raise BridgeRequestError("invalid_offset", "offset must be an integer between 0 and 100000")

        needle = query.strip().casefold()
        matches = []
        for library_id, library_name, record in _records(library_roots_provider):
            summary = _summary(library_id, library_name, record)
            if needle and needle not in _searchable_text(summary, record.manifest):
                continue
            matches.append(summary)

        page = matches[offset : offset + limit]
        return {
            "query": query,
            "offset": offset,
            "limit": limit,
            "total": len(matches),
            "has_more": offset + len(page) < len(matches),
            "items": page,
        }

    def get_block(params: dict[str, Any], _context) -> dict[str, Any]:
        block_id = params.get("block_id")
        if not isinstance(block_id, str) or not block_id.strip() or len(block_id) > 128:
            raise BridgeRequestError("invalid_block_id", "block_id must be a non-empty string of at most 128 characters")

        requested_library_id = params.get("library_id")
        if requested_library_id is not None and (
            not isinstance(requested_library_id, str) or len(requested_library_id) > 64
        ):
            raise BridgeRequestError("invalid_library_id", "library_id must be a string of at most 64 characters")

        matches = [
            (library_id, library_name, record)
            for library_id, library_name, record in _records(library_roots_provider)
            if _text(record.manifest.get("block_id"), maximum=128) == block_id
            and (requested_library_id is None or library_id == requested_library_id)
        ]
        if not matches:
            raise BridgeRequestError("not_found", f"block {block_id!r} was not found")
        if len(matches) > 1:
            raise BridgeRequestError(
                "ambiguous_block_id",
                "block_id exists in more than one registered library; include library_id",
            )

        library_id, library_name, record = matches[0]
        return _details(library_id, library_name, record)

    server.register_request_handler("catalog.search", search)
    server.register_request_handler("catalog.get", get_block)
