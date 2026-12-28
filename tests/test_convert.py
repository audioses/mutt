"""Saving a file as another format, and the save bugs found on the way there."""
import json

import polib
import pytest
from docx import Document

from format_handlers.base.format_handler import FormatHandlerError
from format_handlers.base.manager import FormatManager
from format_handlers.compatibility import LegacyCompatibilityAdapter as Adapter


def convert(source, target, translate=lambda s: s.upper()):
    manager = FormatManager()
    entries = Adapter.to_legacy_format(manager.load_file(source)[0])
    for entry in entries:
        if not entry.get("source_plural"):
            entry["msgstr"] = translate(entry["msgid"])
    manager.save_file(Adapter.from_legacy_format(entries), target, source_path=source)
    return target


@pytest.fixture
def html(tmp_path):
    path = tmp_path / "in.html"
    path.write_text("<html><body><p>one</p><p>two</p></body></html>", encoding="utf-8")
    return path


def test_to_word_text_and_po(html, tmp_path):
    assert [p.text for p in Document(str(convert(html, tmp_path / "o.docx"))).paragraphs] == ["ONE", "TWO"]
    assert convert(html, tmp_path / "o.txt").read_text(encoding="utf-8") == "ONE\nTWO"
    assert [(e.msgid, e.msgstr) for e in polib.pofile(str(convert(html, tmp_path / "o.po")))] == [
        ("one", "ONE"), ("two", "TWO")]


def test_untranslated_entries_convert_as_source(html, tmp_path):
    assert convert(html, tmp_path / "o.txt", lambda s: "").read_text(encoding="utf-8") == "one\ntwo"


@pytest.mark.parametrize("ext", [".json", ".html", ".xlsx", ".pptx", ".xliff", ".csv"])
def test_unsupported_target_is_refused_without_touching_the_file(tmp_path, ext):
    source, target = tmp_path / "in.txt", tmp_path / f"out{ext}"
    source.write_text("one", encoding="utf-8")
    target.write_text("precious", encoding="utf-8")
    with pytest.raises(FormatHandlerError, match="can be converted to .docx, .txt, .po"):
        convert(source, target)
    assert target.read_text(encoding="utf-8") == "precious"


def test_repeated_source_gets_a_context_in_po(tmp_path):
    doc = Document()
    for text in ("Yes", "No", "Yes"):
        doc.add_paragraph(text)
    doc.save(str(tmp_path / "in.docx"))
    po = polib.pofile(str(convert(tmp_path / "in.docx", tmp_path / "o.po")))
    assert len({(e.msgctxt, e.msgid) for e in po}) == 3


def test_po_plurals_are_not_dropped(tmp_path):
    source = tmp_path / "in.po"
    source.write_text('msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
                      'msgid "file"\nmsgid_plural "files"\nmsgstr[0] "dosya"\nmsgstr[1] "dosyalar"\n', encoding="utf-8")
    assert convert(source, tmp_path / "o.txt").read_text(encoding="utf-8") == "dosya | dosyalar"


def test_json_keeps_its_content_when_saved_from_the_app(tmp_path):
    source = tmp_path / "in.json"
    source.write_text('{"menu": {"open": "Open"}, "count": 3}', encoding="utf-8")
    out = convert(source, tmp_path / "o.json")
    assert json.loads(out.read_text(encoding="utf-8")) == {"menu": {"open": "OPEN"}, "count": 3}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_non_english_text_file_round_trips(tmp_path, encoding):
    source = tmp_path / "in.txt"
    text = "çağrı\r\nöğe\r\n" + "ş" * 3000
    source.write_bytes(text.encode(encoding))
    out = convert(source, tmp_path / "o.txt", lambda s: s)
    assert out.read_bytes().decode(encoding) == text


def test_paragraph_text_file_keeps_its_blank_lines(tmp_path):
    source = tmp_path / "in.txt"
    source.write_bytes("Bir.\r\n\r\nİki.".encode())
    assert convert(source, tmp_path / "o.txt", lambda s: s).read_bytes().decode() == "Bir.\r\n\r\nİki."


def test_binary_file_named_txt_is_refused(tmp_path):
    (tmp_path / "x.txt").write_bytes(b"\x89PNG\x00\x01")
    with pytest.raises(FormatHandlerError, match="binary"):
        FormatManager().load_file(tmp_path / "x.txt")


def test_translation_the_old_encoding_cannot_hold_is_saved_as_utf8(tmp_path):
    source = tmp_path / "in.txt"
    source.write_bytes("caf\xe9".encode("latin-1"))
    manager = FormatManager()
    units, _ = manager.load_file(source, encoding="latin-1")
    units[0].target = "çağrı"
    manager.save_file(units, source, source_path=source)
    assert source.read_bytes() == "çağrı".encode("utf-8")


def test_dialogue_keeps_its_speakers(tmp_path):
    source = tmp_path / "in.txt"
    source.write_text("John: Hello\nMary: Hi\nThey leave\n", encoding="utf-8")
    assert convert(source, tmp_path / "o.txt").read_text(encoding="utf-8") == "John: HELLO\nMary: HI\nTHEY LEAVE\n"
    word = Document(str(convert(source, tmp_path / "o.docx")))
    assert [p.text for p in word.paragraphs] == ["John: HELLO", "Mary: HI", "THEY LEAVE"]


def test_untranslated_json_list_stays_a_list(tmp_path):
    source = tmp_path / "in.json"
    source.write_text('{"a": ["x", "y"], "b": [], "c": "z"}', encoding="utf-8")
    out = convert(source, tmp_path / "o.json", lambda s: "Z" if s == "z" else "")
    assert json.loads(out.read_text(encoding="utf-8")) == {"a": ["x", "y"], "b": [], "c": "Z"}


def test_missing_original_word_file_is_an_error_not_a_bare_document(tmp_path):
    source, target = tmp_path / "in.docx", tmp_path / "o.docx"
    doc = Document()
    doc.add_paragraph("one")
    doc.save(str(source))
    units, _ = FormatManager().load_file(source)
    source.unlink()
    with pytest.raises(FormatHandlerError, match="is missing"):
        FormatManager().save_file(units, target, source_path=source)
    assert not target.exists()


def test_dialogue_with_blank_and_repeated_lines_converts_to_po(tmp_path):
    source = tmp_path / "in.txt"
    source.write_text("John: Hi\n\nJohn: Hi\nMary: Yo\nEmpty:\n", encoding="utf-8")
    po = polib.pofile(str(convert(source, tmp_path / "o.po")))
    assert [e.msgid for e in po] == ["Hi", "Hi", "Yo"] and len({e.msgctxt for e in po}) == 3
    assert convert(source, tmp_path / "o.txt").read_text(encoding="utf-8") == (
        "John: HI\n\nJohn: HI\nMary: YO\nEmpty: \n")
