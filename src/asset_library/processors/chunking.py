from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from asset_library.domain.types import ContentTargetInput

_ID_NAMESPACE = uuid.UUID("af9a6499-6e4a-4a89-b2dc-035baea40cb9")
_SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+|(?<=\n)")


@dataclass(frozen=True, slots=True)
class DocumentBlock:
    text: str
    heading_path: str | None = None
    kind: str = "paragraph"


@dataclass(frozen=True, slots=True)
class ParentChunk:
    parent_id: str
    text: str
    heading_path: str | None
    order_index: int
    start_char: int
    end_char: int


@dataclass(frozen=True, slots=True)
class ChildChunk:
    child_id: str
    parent_id: str
    text: str
    heading_path: str | None
    order_index: int
    start_char: int
    end_char: int
    core_start_char: int
    core_end_char: int


def build_parent_chunks(
    blocks: list[DocumentBlock], *, asset_id: str, version_id: str, max_chars: int
) -> list[ParentChunk]:
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    chunks: list[ParentChunk] = []
    current_text: list[str] = []
    current_heading: str | None = None
    current_length = 0
    current_start: int | None = None
    current_end: int | None = None
    document_offset = 0

    def flush() -> None:
        nonlocal current_text, current_length, current_heading, current_start, current_end
        if not current_text:
            return
        body = "\n\n".join(current_text).strip()
        order = len(chunks)
        parent_id = _stable_id(asset_id, version_id, "parent", order)
        chunks.append(
            ParentChunk(
                parent_id=parent_id,
                text=body,
                heading_path=current_heading,
                order_index=order,
                start_char=current_start or 0,
                end_char=current_end
                if current_end is not None
                else (current_start or 0) + len(body),
            )
        )
        current_text = []
        current_length = 0
        current_heading = None
        current_start = None
        current_end = None

    for block in blocks:
        text = block.text.strip()
        if not text:
            document_offset += len(block.text) + 2
            continue
        leading = len(block.text) - len(block.text.lstrip())
        pieces = _split_oversized_ranges(text, max_chars)
        for piece_start, piece_end in pieces:
            piece = text[piece_start:piece_end].strip()
            source_start = document_offset + leading + piece_start
            source_end = source_start + len(piece)
            added = len(piece) + (2 if current_text else 0)
            heading_changed = bool(current_text and block.heading_path != current_heading)
            if current_text and (current_length + added > max_chars or heading_changed):
                flush()
            if not current_text:
                current_heading = block.heading_path
                current_start = source_start
            current_text.append(piece)
            current_length += len(piece) + (2 if len(current_text) > 1 else 0)
            current_end = source_end
        document_offset += len(block.text) + 2
    flush()
    return chunks


def build_child_chunks(
    parents: list[ParentChunk],
    *,
    asset_id: str,
    version_id: str,
    max_chars: int,
    overlap_chars: int,
) -> list[ChildChunk]:
    if max_chars < 1 or overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("chunk size must be positive and overlap must be smaller than chunk size")
    output: list[ChildChunk] = []
    for parent in parents:
        ranges = _sentence_ranges(parent.text)
        # Reserve the overlap budget so every emitted child obeys the configured limit.
        core_ranges = _pack_ranges(ranges, max_chars - overlap_chars)
        previous_tail_start = 0
        parent_children: list[ChildChunk] = []
        for index, (core_start, core_end) in enumerate(core_ranges):
            prefix_start = core_start
            if index and overlap_chars:
                prefix_start = max(previous_tail_start, core_start - overlap_chars)
            child_start, child_end = prefix_start, core_end
            order = len(output) + len(parent_children)
            child_id = _stable_id(asset_id, version_id, "child", parent.order_index, index)
            parent_children.append(
                ChildChunk(
                    child_id=child_id,
                    parent_id=parent.parent_id,
                    text=parent.text[child_start:child_end],
                    heading_path=parent.heading_path,
                    order_index=order,
                    start_char=child_start,
                    end_char=child_end,
                    core_start_char=core_start,
                    core_end_char=core_end,
                )
            )
            previous_tail_start = max(core_start, core_end - overlap_chars)
        output.extend(parent_children)
    return output


def targets_from_chunks(
    children: list[ChildChunk], *, asset_type: str = "text"
) -> list[ContentTargetInput]:
    return [
        ContentTargetInput(
            target_id=child.child_id,
            asset_type=asset_type,
            target_type="text_child",
            text=child.text,
            order_index=child.order_index,
            parent_id=child.parent_id,
            child_id=child.child_id,
            heading_path=child.heading_path,
            start_char=child.start_char,
            end_char=child.end_char,
            metadata={
                "core_start_char": child.core_start_char,
                "core_end_char": child.core_end_char,
            },
        )
        for child in children
    ]


def _sentence_ranges(text: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        end = match.end()
        if end > start and text[start:end].strip():
            ranges.append((start, end))
        start = end
    if start < len(text) and text[start:].strip():
        ranges.append((start, len(text)))
    return ranges or [(0, len(text))]


def _pack_ranges(ranges: list[tuple[int, int]], max_chars: int) -> list[tuple[int, int]]:
    packed: list[tuple[int, int]] = []
    current_start: int | None = None
    current_end = 0
    for start, end in ranges:
        if end - start > max_chars:
            pieces = _split_oversized_span(start, end, max_chars)
            if current_start is not None:
                packed.append((current_start, current_end))
                current_start = None
            packed.extend(pieces)
            continue
        if current_start is not None and end - current_start > max_chars:
            packed.append((current_start, current_end))
            current_start = start
            current_end = end
        elif current_start is None:
            current_start, current_end = start, end
        else:
            current_end = end
    if current_start is not None:
        packed.append((current_start, current_end))
    return packed


def _split_oversized_span(start: int, end: int, max_chars: int) -> list[tuple[int, int]]:
    return [(cursor, min(end, cursor + max_chars)) for cursor in range(start, end, max_chars)]


def _split_oversized(text: str, max_chars: int) -> list[str]:
    return [text[start:end].strip() for start, end in _split_oversized_ranges(text, max_chars)]


def _split_oversized_ranges(text: str, max_chars: int) -> list[tuple[int, int]]:
    if len(text) <= max_chars:
        return [(0, len(text))]
    sentences = _sentence_ranges(text)
    return [span for span in _pack_ranges(sentences, max_chars) if text[span[0] : span[1]].strip()]


def _stable_id(*parts: object) -> str:
    return str(uuid.uuid5(_ID_NAMESPACE, ":".join(str(part) for part in parts)))
