"""Turn a scan, a photo or a PDF into text. No ``wx`` here.

A PDF page that already holds its text is read directly, free and exact. Only
pages that are pictures go to the AI model.
"""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Callable, List, Union

from docx import Document
from PIL import Image, ImageOps, ImageSequence

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp")
_MAX_SIDE = 2200  # enough for small print on A4, still accepted by every provider
_NO_TEXT = "[NO TEXT]"

OCR_PROMPT = (
    "Transcribe all text in this picture, exactly as written and in its original language. Do not "
    "translate, correct, summarise or comment. Follow the reading order. Join the lines of one "
    "paragraph into a single line and put an empty line between paragraphs. Write a table one row "
    "per line, with tabs between cells. Mark anything you cannot read as [illegible]. "
    f"If the picture has no text, answer only {_NO_TEXT}"
)

# A page is its text, or a function that returns the picture to send: (bytes, mime).
Page = Union[str, Callable[[], tuple]]


def alt_text_prompt(near: str) -> str:
    language = (f"Write in the language of this text from the same document: \"{near[:300]}\""
                if near else "Write in English")
    return ("Write alt text for this picture, for a blind reader of the document it is in. One or two "
            "sentences that say what matters in it; include any short text it shows. No introduction "
            f"such as \"image of\". {language}. Answer only with the alt text.")


def encode_image(image) -> tuple:
    """(bytes, mime) of any picture Pillow reads, in a type every provider takes."""
    if not isinstance(image, Image.Image):
        image = Image.open(io.BytesIO(image))
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":  # transparent pictures would turn black
        rgba = image.convert("RGBA")
        image = Image.new("RGB", rgba.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    image.thumbnail((_MAX_SIDE, _MAX_SIDE))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue(), "image/jpeg"


class PasswordNeeded(Exception):
    """The PDF is locked, or the password given is wrong."""


def load_pages(path, password=None) -> List[Page]:
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return _pdf_pages(path, password)
    with Image.open(path) as image:
        # A fax or scanner TIFF holds one page per frame; a GIF's are animation.
        frames = ImageSequence.Iterator(image) if image.format == "TIFF" else [image]
        return [lambda frame=frame.copy(): encode_image(frame) for frame in frames]


def _pdf_pages(path: Path, password) -> List[Page]:
    import pypdfium2 as pdfium
    from pypdfium2.raw import FPDF_ERR_PASSWORD

    pages: List[Page] = []
    try:
        pdf = pdfium.PdfDocument(path, password=password)
    except pdfium.PdfiumError as exc:
        if exc.err_code == FPDF_ERR_PASSWORD:
            raise PasswordNeeded from exc
        raise
    pdf.init_forms()
    for number, page in enumerate(pdf):
        if pdf.formenv:
            page.flatten()  # what was typed into a form is not page text until then,
            page = pdf[number]  # and only shows once the page is loaded again
        text = page.get_textpage().get_text_range().strip()
        if text and not _is_garbled(text) and not _is_scan(page):
            pages.append(join_lines(text))
        else:
            pages.append(lambda page=page: encode_image(
                page.render(scale=_MAX_SIDE / max(page.get_size())).to_pil()))
    return pages


def _is_garbled(text: str) -> bool:
    """Some PDFs number their letters without saying which is which. The page
    looks right, but its text comes out as control and private-use characters."""
    odd = re.findall(r"[\x00\x01\x03-\x08\x0b\x0c\x0e-\x1f\ufffd\ue000-\uf8ff]", text)
    return len(odd) > len(text) / 10


def _is_scan(page) -> bool:
    """Pictures (a scan can come in strips) over half the page make it a scan,
    whatever stamp or page number was typed on top."""
    from pypdfium2.raw import FPDF_PAGEOBJ_IMAGE

    width, height = page.get_size()
    covered = 0
    for obj in page.get_objects(filter=[FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = obj.get_bounds()
        covered += (right - left) * (top - bottom)
    return covered > width * height / 2


def join_lines(text: str) -> str:
    """Undo a PDF's line breaks, so a sentence is one string to translate.

    shortcut: a guess from line length and end punctuation; use the PDF's own
    layout data if real files come out badly joined.
    """
    # \x02 and \ufffe mark a word broken at the line end.
    lines = [line.strip() for line in re.sub(r"[\x02\ufffe](?=[^\r\n])", "", text).splitlines()]
    lengths = sorted(len(line) for line in lines if line)
    # Not the longest line: one wide table row would keep every sentence split.
    full = lengths[len(lengths) * 9 // 10] * 0.6 if lengths else 0
    out, previous = [], ""
    for line in lines:
        if line and previous.endswith(("\x02", "\ufffe")):
            out[-1] = out[-1][:-1] + line
        elif previous and line and len(previous) >= full and not previous.endswith((".", "!", "?", ":", ";")):
            out[-1] += " " + line
        elif line:
            out.append(line)
        previous = line
    return re.sub(r"[\x02\ufffe]", "", "\n\n".join(out))


def read_pages(pages: List[Page], read_image, done: List[str], failed: List[str],
               report=lambda number: None) -> None:
    """Append each page's text to ``done``. A page that fails leaves a marker
    there and its reason in ``failed``, so the pages around it are not paid for
    again. Two failures in a row mean the service is down: stop. ``report``
    may raise to cancel."""
    broken = False
    for number, page in enumerate(pages, 1):
        report(number)
        if not isinstance(page, str):
            try:
                picture = page()
                report(number)  # cancelled while drawing the page: send nothing
                page = read_image(OCR_PROMPT, *picture)
            except InterruptedError:
                raise
            except Exception as exc:  # noqa: BLE001 - reported per page
                failed.append(f"Page {number} could not be read: {exc}")
                done.append(f"[Page {number} could not be read]")
                if broken:
                    return
                broken = True
                continue
            page = "" if page.strip().strip(".") == _NO_TEXT else page
        broken = False
        done.append(page)


def write_docx(pages: List[str], path) -> None:
    document = Document()
    for number, page in enumerate(pages):
        if number:
            document.add_page_break()
        # Word rejects control characters, which PDFs do contain.
        for paragraph in re.sub(r"[\x00-\x08\x0b-\x1f\ufffe\uffff]", "", page).split("\n\n"):
            if paragraph.strip():
                document.add_paragraph(paragraph.strip())
    document.save(str(path))
