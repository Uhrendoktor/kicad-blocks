"""Check local links, heading anchors and image descriptions without network access."""

from __future__ import annotations

import sys
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from github_slugger import GithubSlugger
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
MARKDOWN = MarkdownIt("commonmark").enable("table")


class Document(HTMLParser):
    """Use Markdown tokens for structure and the HTML parser for raw tags only."""

    def __init__(self, source: str):
        super().__init__()
        self.links: list[tuple[int, str]] = []
        self.errors: list[tuple[int, str]] = []
        self.anchors: set[str] = set()
        slugger = GithubSlugger()
        tokens = MARKDOWN.parse(source)
        for index, block in enumerate(tokens):
            self.line = block.map[0] + 1 if block.map else 1
            if block.type == "html_block":
                self._html(block.content)
            elif block.type == "inline":
                children = block.children or []
                if tokens[index - 1].type == "heading_open":
                    title = "".join(t.content for t in children if t.type in {"text", "code_inline"})
                    self.anchors.add(slugger.slug(title))
                for token in children:
                    if token.type == "link_open":
                        self.links.append((self.line, token.attrGet("href")))
                    elif token.type == "image" and not token.content.strip():
                        self.errors.append((self.line, "Markdown image is missing alt text"))
                    elif token.type == "html_inline":
                        self._html(token.content)
                    elif token.type in {"softbreak", "hardbreak"}:
                        self.line += 1

    def _html(self, content: str) -> None:
        self.reset()
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        line = self.line + self.getpos()[0] - 1
        if tag == "a" and attributes.get("href"):
            self.links.append((line, attributes["href"]))
        if tag == "img" and not (attributes.get("alt") or "").strip():
            self.errors.append((line, "HTML image is missing alt text"))


@lru_cache(maxsize=128)
def read_document(path: Path) -> Document:
    return Document(path.read_text(encoding="utf-8"))


def validate_file(path: Path) -> list[str]:
    document = read_document(path)
    errors = document.errors.copy()
    for line, target in document.links:
        url = urlsplit(target)
        if url.scheme or url.netloc:
            continue
        dest = (path.parent / unquote(url.path)).resolve() if url.path else path
        if not dest.is_file():
            errors.append((line, f"local target does not exist: {target}"))
        elif url.fragment and unquote(url.fragment) not in read_document(dest).anchors:
            errors.append((line, f"missing heading anchor #{url.fragment} in {dest.relative_to(ROOT)}"))
    return [f"{path.relative_to(ROOT)}:{line}: {message}" for line, message in errors]


def main() -> int:
    files = [ROOT / "README.md", ROOT / "CHANGELOG.md", ROOT / "native/README.md"]
    for folder in ("docs", "examples"):
        files.extend(sorted((ROOT / folder).rglob("*.md")))
    errors = [error for path in files for error in validate_file(path)]
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Checked links, anchors and image descriptions in {len(files)} Markdown files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
