"""Extract bounded text and preserve source locations."""

import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import PurePath


class InvalidDocument(ValueError):
    pass


@dataclass(frozen=True)
class Section:
    text: str
    page: int | None = None
    heading: str | None = None


class VisibleHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "head"}:
            self.hidden += 1
        if not self.hidden and tag in {"p", "br", "div", "li", "tr"}:
            self.parts.append("\n")
        if not self.hidden and re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n# ")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template", "head"}:
            self.hidden = max(0, self.hidden - 1)
        if re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def headings(text: str) -> list[Section]:
    groups = re.split(r"^#{1,6}[ \t]+(.+)$", text, flags=re.MULTILINE)
    return [Section(groups[0])] + [
        Section(groups[i + 1], heading=groups[i].strip()[:240]) for i in range(1, len(groups), 2)
    ]


SUPPORTED = {"txt", "md", "markdown", "csv", "html", "htm", "docx", "pdf"}


def file_type(filename: str) -> str:
    kind = PurePath(filename).suffix.lower().lstrip(".")
    if kind not in SUPPORTED:
        raise InvalidDocument("Unsupported document type")
    return kind


def parse(content: bytes, kind: str) -> list[Section]:
    """Raise a safe, actionable error for malformed or empty files."""
    try:
        sections = extract(content, kind)
    except InvalidDocument:
        raise
    except Exception as exc:
        raise InvalidDocument("Malformed or unreadable document") from exc
    cleaned = []
    for section in sections:
        normalized = unicodedata.normalize("NFKC", section.text)
        normalized = re.sub(r"[^\S\n]+", " ", normalized).strip()
        if normalized:
            cleaned.append(Section(normalized, section.page, section.heading))
    if not cleaned:
        message = (
            "PDF has no extractable text. OCR is required."
            if kind == "pdf"
            else ("Document contains no extractable text")
        )
        raise InvalidDocument(message)
    if sum(len(section.text) for section in cleaned) > 2_000_000:
        raise InvalidDocument("Extracted text exceeds the indexing limit")
    return cleaned


def extract(content: bytes, kind: str) -> list[Section]:
    if kind == "pdf":
        import pymupdf

        if not content.startswith(b"%PDF-"):
            raise InvalidDocument("Invalid PDF signature")
        with pymupdf.open(stream=content, filetype="pdf") as pdf:
            if pdf.needs_pass or len(pdf) > 500:
                raise InvalidDocument("Encrypted PDF or PDF over 500 pages")
            return [Section(page.get_text(), i) for i, page in enumerate(pdf, 1)]
    if kind == "docx":
        from docx import Document

        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 1000 or sum(entry.file_size for entry in entries) > 30_000_000:
                raise InvalidDocument("DOCX archive exceeds expansion limits")
            if "word/document.xml" not in archive.namelist():
                raise InvalidDocument("Invalid DOCX structure")
        doc = Document(io.BytesIO(content))
        lines = [
            ("# " if p.style and p.style.name.startswith("Heading") else "") + p.text
            for p in doc.paragraphs
        ]
        for table in doc.tables:
            lines.extend(" | ".join(cell.text for cell in row.cells) for row in table.rows)
        return headings("\n".join(lines))
    text = content.decode("utf-8-sig")
    if any(ord(char) < 32 and char not in "\n\r\t" for char in text):
        raise InvalidDocument("Text documents must contain UTF-8 text")
    if kind in {"html", "htm"}:
        html = VisibleHTML()
        html.feed(text)
        html.close()
        return headings("".join(html.parts))
    if kind == "csv":
        rows = list(csv.reader(io.StringIO(text), strict=True))
        if not rows or not rows[0]:
            return []
        return [
            Section("\n".join(f"{header}: {value}" for header, value in zip(rows[0], row)))
            for row in rows[1:]
            if any(row)
        ] or [Section(" | ".join(rows[0]))]
    return headings(text) if kind in {"md", "markdown"} else [Section(text)]
