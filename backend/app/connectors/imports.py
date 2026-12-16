"""Interpret a connector read for the document picker without saving a review."""

import json
import re
from typing import Literal

from mcp import types
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.api.schemas import ArticleRequest


class ImportReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    remote_name: str = Field(min_length=1, max_length=128)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    arguments: dict[str, JsonValue]


class ImportItem(BaseModel):
    id: str
    title: str
    url: str | None = None


class ImportItems(BaseModel):
    kind: Literal["items"] = "items"
    items: list[ImportItem]


class ImportDocument(ArticleRequest):
    kind: Literal["document"] = "document"
    title: str | None = None


type ImportPreview = ImportItems | ImportDocument


def _first_text(data: dict[str, object], *names: str) -> str | None:
    for name in names:
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _item(value: object) -> ImportItem | None:
    if not isinstance(value, dict):
        return None
    url = _first_text(value, "url", "webUrl", "permalink", "uri")
    item_id = _first_text(value, "id", "item_id", "document_id", "page_id") or url
    if item_id is None:
        return None
    title = _first_text(value, "title", "name", "subject") or item_id
    return ImportItem(id=item_id, title=title, url=url)


def _document(article: str, title: str | None = None) -> ImportDocument:
    # Keep the full preview text so the saved-review instruction detector sees the original.
    if "\x00" in article:
        raise ValueError("This document contains a character that cannot be saved.")
    try:
        article.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("This document contains a character that cannot be saved.") from None
    return ImportDocument(article=article, title=title)


def _structured(value: object, depth: int = 0) -> ImportPreview | None:
    if depth >= 6:
        return None
    if isinstance(value, list):
        items = [item for entry in value if (item := _item(entry)) is not None]
        return ImportItems(items=items) if items or not value else None
    if isinstance(value, str):
        return _document(value) if value.strip() else None
    if not isinstance(value, dict):
        return None
    for name in ("items", "results", "documents", "pages"):
        items = value.get(name)
        if isinstance(items, list):
            return _structured(items, depth + 1)
    if article := _first_text(value, "article", "body", "text", "markdown", "content"):
        return _document(article, _first_text(value, "title", "name", "subject"))
    for name in ("result", "document", "data", "page"):
        if name in value and (preview := _structured(value[name], depth + 1)) is not None:
            return preview
    if item := _item(value):
        return ImportItems(items=[item])
    return None


def import_preview(result: types.CallToolResult) -> ImportPreview:
    if result.isError:
        raise ValueError("The connected app could not read the requested item.")
    if result.structuredContent is not None:
        preview = _structured(result.structuredContent)
        if preview is not None:
            return preview

    pieces = []
    links = []
    for block in result.content:
        if isinstance(block, types.ResourceLink):
            links.append(ImportItem(id=str(block.uri), title=block.title or block.name))
        elif isinstance(block, types.EmbeddedResource) and isinstance(
            block.resource, types.TextResourceContents
        ):
            pieces.append(block.resource.text)
        elif isinstance(block, types.TextContent):
            try:
                decoded = json.loads(block.text)
            except (json.JSONDecodeError, RecursionError):
                pieces.append(block.text)
            else:
                if (preview := _structured(decoded)) is not None:
                    return preview
    if links:
        return ImportItems(items=links)
    text = "\n\n".join(pieces)
    if text.strip():
        return _document(text)
    raise ValueError("This tool did not return a document or an item list.")


def document_body(preview: ImportPreview, tool_name: str) -> ImportPreview:
    """Unwrap a Notion page for the plain-text review editor."""
    if tool_name != "notion-fetch" or not isinstance(preview, ImportDocument):
        return preview
    article = preview.article
    if not article.startswith('Here is the result of "fetch" for the Page with URL '):
        return preview
    header, opening, content = article.partition("\n<content>\n")
    body, closing, tail = content.rpartition("\n</content>")
    if not opening or not closing or tail.strip() != "</page>" or not body.strip():
        return preview
    title = preview.title
    _, properties, remainder = header.partition("\n<properties>\n")
    if properties:
        try:
            metadata = json.loads(remainder.partition("\n</properties>")[0])
        except (json.JSONDecodeError, RecursionError):
            metadata = None
        if isinstance(metadata, dict):
            title = _first_text(metadata, "title") or title
    body = re.sub(r"(?m)^[ \t]*<p[ \t]*/>[ \t]*$", "", body).rstrip()
    body = re.sub(r"\\\$(?=\d)", "$", body)
    if not body.strip():
        raise ValueError("This Notion page does not contain any text.")
    return _document(body, title)
