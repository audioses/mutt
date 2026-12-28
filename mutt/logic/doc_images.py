"""List, describe and remove the pictures in a Word file. No ``wx`` here.

Works on the package rather than through ``docx.Document`` so that templates
and macro files open too, and so headers, footers, notes and text boxes are
covered. Removing a picture leaves its paragraph in place: an open translation
addresses paragraphs by number.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from docx.opc.oxml import serialize_part_xml
from docx.opc.part import XmlPart
from docx.oxml.parser import parse_xml
from docx.package import Package

from format_handlers.office._zip_safety import assert_safe_office_zip

WORD_EXTENSIONS = (".docx", ".docm", ".dotx", ".dotm")

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_PIC = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_V = "{urn:schemas-microsoft-com:vml}"
_DECORATIVE = "{http://schemas.microsoft.com/office/drawing/2017/decorative}decorative"

_PART_NAME = re.compile(r"/word/(document|header|footer|footnotes|endnotes|comments)\d*\.xml$")
_PLACES = {"document": "body", "footnotes": "footnote", "endnotes": "endnote", "comments": "comment"}


@dataclass
class DocImage:
    place: str                # "body", "header", ...
    near: str                 # text of its paragraph, or of the closest one before it
    kind: str                 # file type, e.g. "png"
    blob: Optional[bytes]     # None for a picture that is only linked
    _element: object          # pic:pic, a:blipFill of a filled shape, or v:imagedata

    def _alt_holder(self):
        """(element, attribute) where Word reads this picture's alt text."""
        el = self._element
        if el.tag == _V + "imagedata":
            return el.getparent(), "alt"
        drawing = _ancestor(el, _W + "drawing")
        if el.tag == _PIC + "pic" and el.getparent().getparent().getparent() not in list(drawing):
            return el.find(f"{_PIC}nvPicPr/{_PIC}cNvPr"), "descr"  # inside a group
        return drawing.find(f"*/{_WP}docPr"), "descr"

    @property
    def alt(self) -> str:
        holder, name = self._alt_holder()
        return (holder.get(name) or "").strip() if holder is not None else ""

    def label(self) -> str:
        """One line that makes sense read aloud on its own."""
        alt = f"alt text: {self.alt}" if self.alt else "no alt text"
        near = f", near \"{self.near[:80]}\"" if self.near else ""
        return f"{self.kind} in {self.place}, {alt}{near}"


def _ancestor(el, tag):
    return next(el.iterancestors(tag), None)


def _own_text(paragraph) -> str:
    """Text of a paragraph without the text boxes anchored in it."""
    return "".join(t.text or "" for t in paragraph.iter(_W + "t")
                   if _ancestor(t, _W + "p") is paragraph).strip()


class WordImages:
    def __init__(self, path):
        assert_safe_office_zip(Path(path))
        self._package = Package.open(str(path))
        self._roots = []  # (part, xml root, place)
        for part in self._package.iter_parts():
            match = _PART_NAME.match(str(part.partname))
            if match:
                root = part.element if isinstance(part, XmlPart) else parse_xml(part.blob)
                self._roots.append((part, root, _PLACES.get(match[1], match[1])))
        if not self._roots:
            raise ValueError("This is not a Word document.")
        self._roots.sort(key=lambda item: item[2] != "body")  # the body reads first

    def images(self) -> List[DocImage]:
        found = []
        for part, root, place in self._roots:
            near = ""
            for el in root.iter():
                if el.tag == _W + "p":
                    near = _own_text(el) or near
                    continue
                rid = self._image_rid(el)
                if rid is None or self._is_duplicate_fallback(el):
                    continue
                rel = part.rels.get(rid)
                if rel is None:
                    kind, blob = "missing picture", None
                elif rel.is_external:
                    kind, blob = "linked picture", None
                else:
                    kind, blob = rel.target_part.partname.ext, rel.target_part.blob
                found.append(DocImage(place, near, kind, blob, el))
        return found

    @staticmethod
    def _image_rid(el) -> Optional[str]:
        """The relationship id when ``el`` is a picture, else ``None``."""
        if el.tag == _V + "imagedata":
            # An embedded object's preview goes with the object, not alone.
            if _ancestor(el, _W + "object") is not None:
                return None
            return el.get(_R + "id") or ""
        if el.tag == _PIC + "pic" or (el.tag == _A + "blipFill" and _ancestor(el, _W + "drawing") is not None):
            blip = el.find(f".//{_A}blip")
            if blip is not None:
                return blip.get(_R + "embed") or blip.get(_R + "link") or ""
        return None

    def _is_duplicate_fallback(self, el) -> bool:
        """Word stores newer drawings twice; the old-format copy is not a
        second picture. It counts only when the new one holds no picture (ink)."""
        fallback = _ancestor(el, _MC + "Fallback")
        if fallback is None:
            return False
        return any(self._image_rid(other) is not None
                   for choice in fallback.getparent().findall(_MC + "Choice") for other in choice.iter())

    def set_alt(self, image: DocImage, text: str) -> None:
        holder, name = image._alt_holder()
        if holder is None:
            raise ValueError("Word keeps no alt text for this kind of picture.")
        holder.set(name, " ".join(text.split()))
        for mark in holder.iter(_DECORATIVE):  # Word ignores alt text on these
            mark.set("val", "0")

    def remove(self, *images: DocImage) -> None:
        """Take pictures out, then their files unless something else shows them."""
        for image in images:
            self._remove_element(image._element)
        self._drop_unused_media()

    def _remove_element(self, el) -> None:
        fallback = _ancestor(el, _MC + "Fallback")
        if fallback is not None:  # ink: the new-format half is the same drawing
            alternate = fallback.getparent()
            if alternate.find(f"{_MC}Choice//{_W}txbxContent") is None:
                alternate.getparent().remove(alternate)
                return
        alternates = list(el.iterancestors(_MC + "AlternateContent"))
        if el.tag == _A + "blipFill":
            el.getparent().replace(el, el.makeelement(_A + "noFill"))
        elif el.tag == _V + "imagedata":
            shape = el.getparent()
            shape.remove(el)
            if shape.find(f".//{_W}txbxContent") is None:
                self._remove_up_to_run(shape, keep_while=lambda box: any(
                    child.tag != _V + "shapetype" for child in box))
        else:
            self._remove_up_to_run(el, keep_while=lambda box: (
                box.find(f".//{_PIC}pic") is not None or box.find(f".//{_W}txbxContent") is not None
                or box.tag not in (_A + "graphicData", _A + "graphic", _WP + "inline", _WP + "anchor", _W + "drawing")))
        for alternate in alternates:
            # The old-format copy would still show the picture.
            for fallback in alternate.findall(_MC + "Fallback"):
                if _ancestor(el, _MC + "Fallback") is not fallback:
                    alternate.remove(fallback)
            if not any(len(branch) for branch in alternate) and alternate.getparent() is not None:
                alternate.getparent().remove(alternate)

    @staticmethod
    def _remove_up_to_run(el, keep_while) -> None:
        """Remove ``el`` and each wrapper around it that is now empty."""
        box = el.getparent()
        box.remove(el)
        while box is not None and box.tag != _W + "r" and not box.tag.startswith(_MC) and not keep_while(box):
            box, emptied = box.getparent(), box
            box.remove(emptied)

    def _drop_unused_media(self) -> None:
        for part, root, _ in self._roots:
            used = {value for el in root.iter() for value in el.attrib.values()}
            for rid, rel in list(part.rels.items()):
                is_media = rel.reltype.endswith(("/image", "/hdphoto")) or (
                    not rel.is_external and str(rel.target_part.partname).startswith(("/word/media/", "/word/ink/")))
                if is_media and rid not in used:
                    del part.rels[rid]
        # The file's own preview thumbnail is a picture of page one.
        for rid, rel in list(self._package.rels.items()):
            if rel.reltype.endswith("/thumbnail"):
                del self._package.rels[rid]

    def leftover_count(self) -> int:
        """Picture files still inside: list bullets, SmartArt, chart and page
        backgrounds, previews of embedded objects, and anything still listed."""
        return sum("/media/" in str(part.partname) for part in self._package.iter_parts())

    def save(self, path) -> None:
        """Write to a temporary file first, so a failure never leaves half a document."""
        for part, root, _ in self._roots:
            if not isinstance(part, XmlPart):
                part._blob = serialize_part_xml(root)
        path = Path(path)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".mutt_", suffix=path.suffix)
        os.close(fd)
        try:
            self._package.save(tmp)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
