from __future__ import annotations

import re
from pathlib import Path

from asset_library.domain.types import ProcessingResult, RuntimeConfig
from asset_library.processors.chunking import (
    DocumentBlock,
    build_child_chunks,
    build_parent_chunks,
    targets_from_chunks,
)


class TextProcessor:
    def process(
        self,
        path: str | Path,
        asset_id: str,
        version_id: str,
        config: RuntimeConfig,
        **kwargs: object,
    ) -> ProcessingResult:
        source_path = Path(path)
        suffix = source_path.suffix.lower()
        if suffix not in {".txt", ".md", ".markdown", ".docx"}:
            raise ValueError("text files must be TXT, Markdown, or DOCX")
        if suffix == ".docx":
            blocks = self._extract_docx(source_path)
        elif suffix in {".md", ".markdown"}:
            blocks = self._extract_markdown(source_path)
        else:
            blocks = self._extract_plain_text(source_path)
        blocks = [block for block in blocks if block.text.strip()]
        if not blocks:
            raise ValueError("document contains no readable text")

        parents = build_parent_chunks(
            blocks,
            asset_id=asset_id,
            version_id=version_id,
            max_chars=config.parent_chunk_chars,
        )
        children = build_child_chunks(
            parents,
            asset_id=asset_id,
            version_id=version_id,
            max_chars=config.child_chunk_chars,
            overlap_chars=config.chunk_overlap_chars,
        )
        targets = targets_from_chunks(children)
        return ProcessingResult(
            targets=targets,
            metadata={
                "title": source_path.stem,
                "source_format": suffix.lstrip("."),
                "parents": [
                    {
                        "parent_id": parent.parent_id,
                        "text": parent.text,
                        "heading_path": parent.heading_path,
                        "order_index": parent.order_index,
                        "start_char": parent.start_char,
                        "end_char": parent.end_char,
                    }
                    for parent in parents
                ],
                "children": [
                    {
                        "child_id": child.child_id,
                        "parent_id": child.parent_id,
                        "text": child.text,
                        "heading_path": child.heading_path,
                        "order_index": child.order_index,
                        "start_char": child.start_char,
                        "end_char": child.end_char,
                        "core_start_char": child.core_start_char,
                        "core_end_char": child.core_end_char,
                    }
                    for child in children
                ],
            },
        )

    @staticmethod
    def _extract_plain_text(path: Path) -> list[DocumentBlock]:
        raw = path.read_bytes()
        text = _decode_text(raw)
        return _paragraph_blocks(text)

    @staticmethod
    def _extract_markdown(path: Path) -> list[DocumentBlock]:
        text = _decode_text(path.read_bytes())
        heading_stack: list[tuple[int, str]] = []
        blocks: list[DocumentBlock] = []
        current: list[str] = []
        current_heading: str | None = None

        def flush() -> None:
            nonlocal current
            if current:
                body = "\n".join(current).strip()
                if body:
                    blocks.append(DocumentBlock(body, current_heading, "markdown"))
                current = []

        for line in text.splitlines():
            heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line)
            if heading:
                flush()
                level = len(heading.group(1))
                title = heading.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                current_heading = " / ".join(item[1] for item in heading_stack)
                blocks.append(DocumentBlock(title, current_heading, "heading"))
                continue
            if not line.strip():
                flush()
                continue
            current.append(line.rstrip())
        flush()
        return blocks

    @staticmethod
    def _extract_docx(path: Path) -> list[DocumentBlock]:
        try:
            from docx import Document
            from docx.oxml.table import CT_Tbl
            from docx.oxml.text.paragraph import CT_P
            from docx.table import Table
            from docx.text.paragraph import Paragraph
        except ImportError as exc:
            raise RuntimeError("python-docx is required for DOCX documents") from exc

        document = Document(path)
        blocks: list[DocumentBlock] = []
        heading_stack: list[tuple[int, str]] = []
        body = document.element.body
        for child in body.iterchildren():
            if isinstance(child, CT_P):
                paragraph = Paragraph(child, document)
                value = paragraph.text.strip()
                if not value:
                    continue
                style_name = (paragraph.style.name or "").strip()
                match = re.fullmatch(r"Heading\s+(\d+)", style_name, re.IGNORECASE)
                if match:
                    level = max(1, min(6, int(match.group(1))))
                    while heading_stack and heading_stack[-1][0] >= level:
                        heading_stack.pop()
                    heading_stack.append((level, value))
                    blocks.append(
                        DocumentBlock(value, " / ".join(x[1] for x in heading_stack), "heading")
                    )
                else:
                    heading = " / ".join(x[1] for x in heading_stack) or None
                    blocks.append(DocumentBlock(value, heading, "paragraph"))
            elif isinstance(child, CT_Tbl):
                table = Table(child, document)
                heading = " / ".join(x[1] for x in heading_stack) or None
                for row in table.rows:
                    cells = [cell.text.strip().replace("\n", " / ") for cell in row.cells]
                    line = " | ".join(cells)
                    if line.strip(" |"):
                        blocks.append(DocumentBlock(line, heading, "table_row"))
        return blocks


def _decode_text(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "gb18030", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("text file encoding is not supported")


def _paragraph_blocks(text: str) -> list[DocumentBlock]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return [
        DocumentBlock(item.strip()) for item in re.split(r"\n\s*\n+", normalized) if item.strip()
    ]
