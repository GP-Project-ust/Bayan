"""Normalize chat-model responses into plain text.

Providers differ in the shape of ``response.content``: classic models return a
string, while Gemini (langchain-google-genai) may return a list of content
blocks such as ``[{"type": "text", "text": "...", "extras": {"signature": ...}}]``.
Rendering that list with ``str()`` leaks provider metadata into answers and
reports, so every agent must go through this helper.
"""

from __future__ import annotations

from typing import Any

_TEXT_BLOCK_TYPES = {None, "text", "output_text"}


def content_text(content: Any) -> str:
    """Extract user-visible text from a model content payload."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        pieces: list[str] = []
        for block in content:
            if isinstance(block, str):
                piece = block.strip()
                if piece:
                    pieces.append(piece)
            elif isinstance(block, dict):
                block_type = block.get("type")
                text = block.get("text")
                if (
                    isinstance(text, str)
                    and text.strip()
                    and block_type in _TEXT_BLOCK_TYPES
                ):
                    pieces.append(text.strip())
            else:
                text = getattr(block, "text", None)
                if isinstance(text, str) and text.strip():
                    pieces.append(text.strip())
        return "\n".join(pieces).strip()
    if isinstance(content, dict):
        return content_text([content])
    return str(content).strip()


def response_text(response: Any) -> str:
    """Extract plain text from a LangChain response (or raw content)."""
    content = response.content if hasattr(response, "content") else response
    return content_text(content)
