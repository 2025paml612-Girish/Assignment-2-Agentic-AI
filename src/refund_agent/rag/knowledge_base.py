"""Loads the knowledge base: markdown files with YAML front matter, chunked by '## §n' sections."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_SECTION_RE = re.compile(r"^## (§\d+)\s+(.*)$", re.M)


def _parse(path: Path) -> tuple[dict[str, Any], str]:
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"{path} has no front matter")
    _, fm, body = raw.split("---", 2)
    return yaml.safe_load(fm), body


class KnowledgeBase:
    def __init__(self, kb_dir: Path):
        self.kb_dir = kb_dir
        manifest = json.loads((kb_dir / "manifest.json").read_text(encoding="utf-8"))
        self.approved_ids: set[str] = set(manifest["approved_doc_ids"])
        self.docs: dict[str, dict[str, Any]] = {}
        self.chunks: list[dict[str, Any]] = []
        for path in sorted(kb_dir.rglob("*.md")):
            meta, body = _parse(path)
            meta["path"] = str(path.relative_to(kb_dir))
            self.docs[meta["doc_id"]] = meta
            matches = list(_SECTION_RE.finditer(body))
            for i, m in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
                section, heading = m.group(1), m.group(2).strip()
                text = body[m.end():end].strip()
                self.chunks.append({
                    "id": f"{meta['doc_id']}{section}",
                    "section": section,
                    "heading": heading,
                    "text": f"{heading}. {text}",
                    "meta": meta,
                })

    def chunks_of(self, source_type: str) -> list[dict[str, Any]]:
        return [c for c in self.chunks if c["meta"]["source_type"] == source_type]


@lru_cache(maxsize=4)
def load_kb(kb_dir: str) -> KnowledgeBase:
    return KnowledgeBase(Path(kb_dir))
