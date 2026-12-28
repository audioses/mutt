"""Reading text from scans and PDFs, with the model faked."""
import base64
import io

import pytest
from docx import Document
from PIL import Image, ImageDraw

from ai_translator import AITranslator
from mutt.logic.ocr import PasswordNeeded, encode_image, join_lines, load_pages, read_pages, write_docx
from mutt.modes.post_edit import PostEditMode


def pdf_with_text(*lines) -> bytes:
    """A one-page PDF with real text, written by hand."""
    ops = "BT /F1 12 Tf 50 700 Td " + " ".join(f"({line}) Tj 0 -14 Td" for line in lines) + " ET"
    objects = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
               "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
               "/Resources<</Font<</F1 5 0 R>>>>>>",
               f"<</Length {len(ops)}>>stream\n{ops}\nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    return build_pdf(objects)


def build_pdf(objects) -> bytes:
    out, offsets = b"%PDF-1.4\n", []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj{obj}endobj\n".encode()
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + f"trailer<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF".encode()


def scan():
    image = Image.new("RGB", (850, 1100), "white")
    ImageDraw.Draw(image).text((100, 100), "scan", fill="black")
    return image


def test_pdf_with_text_never_reaches_the_model(tmp_path):
    (tmp_path / "a.pdf").write_bytes(pdf_with_text("Hello from a file."))
    assert load_pages(tmp_path / "a.pdf") == ["Hello from a file."]


def test_scanned_pdf_pages_become_pictures(tmp_path):
    scan().save(tmp_path / "s.pdf", save_all=True, append_images=[scan()])
    pages = load_pages(tmp_path / "s.pdf")
    assert len(pages) == 2 and all(callable(p) for p in pages)
    data, mime = pages[1]()
    assert mime == "image/jpeg" and max(Image.open(io.BytesIO(data)).size) == 2200


def test_broken_pdf_raises(tmp_path):
    (tmp_path / "b.pdf").write_bytes(b"not a pdf")
    with pytest.raises(Exception):
        load_pages(tmp_path / "b.pdf")


def test_every_page_of_a_tiff_is_its_own_picture(tmp_path):
    Image.new("RGB", (10, 10), "red").save(
        tmp_path / "f.tif", save_all=True, append_images=[Image.new("RGB", (10, 10), "blue")])
    pages = load_pages(tmp_path / "f.tif")
    colours = [Image.open(io.BytesIO(p()[0])).getpixel((5, 5)) for p in pages]
    assert len(colours) == 2 and colours[0][0] > 200 and colours[1][2] > 200


def test_transparent_picture_gets_a_white_background():
    data, _ = encode_image(Image.new("RGBA", (5, 5), (0, 0, 0, 0)))
    assert Image.open(io.BytesIO(data)).getpixel((2, 2)) == (255, 255, 255)


def test_lines_of_one_sentence_are_joined():
    assert join_lines("This sentence runs over\r\ntwo lines of the page.\r\nNext one.\r\nHead\r\nBody text") == (
        "This sentence runs over two lines of the page.\n\nNext one.\n\nHead\n\nBody text")
    assert join_lines("a long hyphen\x02\r\nated word") == "a long hyphenated word"


def test_one_very_long_line_does_not_keep_sentences_split():
    body = ["This line is one of many in a paragraph that", "keeps going over the lines of a normal page and"] * 8
    text = join_lines("\r\n".join(["Table row " * 30] + body + ["ends here."]))
    assert text.count("\n\n") <= 1


def test_text_layer_of_unmapped_letters_goes_to_the_model(tmp_path):
    (tmp_path / "g.pdf").write_bytes(pdf_with_text(r"\001\004\005\006\007 \010\004\006"))
    assert callable(load_pages(tmp_path / "g.pdf")[0])


def test_a_few_symbol_bullets_are_not_garbled(tmp_path):
    (tmp_path / "b.pdf").write_bytes(pdf_with_text(r"\001 First point of the list", r"\001 Second point of it"))
    assert "First point" in load_pages(tmp_path / "b.pdf")[0]


def test_filled_form_values_are_read(tmp_path):
    from pypdfium2 import PdfDocument

    look = "BT /F1 12 Tf 2 5 Td (Phoebe) Tj ET"
    objects = ["<</Type/Catalog/Pages 2 0 R/AcroForm<</Fields[6 0 R]>>>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
               "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Annots[6 0 R]"
               "/Resources<</Font<</F1 5 0 R>>>>>>",
               "<</Length 35>>stream\nBT /F1 12 Tf 50 700 Td (Name:) Tj ET\nendstream",
               "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
               "<</Type/Annot/Subtype/Widget/FT/Tx/T(n)/V(Phoebe)/F 4/Rect[100 695 300 715]/AP<</N 7 0 R>>>>",
               f"<</Type/XObject/Subtype/Form/BBox[0 0 200 20]/Resources<</Font<</F1 5 0 R>>>>/Length {len(look)}>>"
               f"stream\n{look}\nendstream"]
    (tmp_path / "f.pdf").write_bytes(build_pdf(objects))
    assert "Phoebe" not in PdfDocument(tmp_path / "f.pdf")[0].get_textpage().get_text_range()
    assert "Phoebe" in load_pages(tmp_path / "f.pdf")[0]


def test_locked_pdf_asks_for_its_password(tmp_path, monkeypatch):
    import pypdfium2
    from pypdfium2.raw import FPDF_ERR_PASSWORD

    def locked(path, password=None):
        raise pypdfium2.PdfiumError("locked", err_code=FPDF_ERR_PASSWORD)

    monkeypatch.setattr(pypdfium2, "PdfDocument", locked)
    with pytest.raises(PasswordNeeded):
        load_pages(tmp_path / "x.pdf")


def pictures(*names):
    return [lambda name=name: (name.encode(), "m") for name in names]


def test_one_bad_page_leaves_a_marker_and_the_rest_is_read():
    def read_image(prompt, data, mime):
        if data == b"bad":
            raise RuntimeError("blocked")
        return "[NO TEXT]" if data == b"blank" else data.decode()

    done, failed = [], []
    read_pages(pictures("blank", "one", "bad") + ["typed"] + pictures("bad", "two"), read_image, done, failed)
    assert done == ["", "one", "[Page 3 could not be read]", "typed", "[Page 5 could not be read]", "two"]
    assert failed == ["Page 3 could not be read: blocked", "Page 5 could not be read: blocked"]


def test_two_failures_in_a_row_stop_the_run():
    calls = []

    def read_image(prompt, data, mime):
        calls.append(data)
        raise RuntimeError("no credit")

    read_pages(pictures("a", "b", "c", "d"), read_image, [], [])
    assert calls == [b"a", b"b"]


@pytest.mark.parametrize("cancel_at", [3, 4])  # before page 2 is drawn, and after
def test_cancelling_sends_no_further_pages(cancel_at):
    calls, done, reports = [], [], []

    def report(number):
        reports.append(number)
        if len(reports) == cancel_at:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        read_pages(pictures("a", "b", "c"), lambda p, d, m: calls.append(d) or "text", done, [], report)
    assert calls == [b"a"] and done == ["text"]


def test_word_output_drops_characters_word_rejects(tmp_path):
    write_docx(["Bir\x0c.\n\nİki\r\nüç", "", "Son"], tmp_path / "o.docx")
    assert [p.text for p in Document(str(tmp_path / "o.docx")).paragraphs if p.text.strip()] == [
        "Bir.", "İki\nüç", "Son"]


# ------------------------------------------------------------------ the model
def test_picture_is_sent_inline(fake_openai):
    t = AITranslator("Custom (OpenAI-Compatible)", "k", "m", extra_settings={"base_url": "http://localhost:1/v1"})
    assert t.read_image("Read", b"abc", "image/jpeg") == "translated-text"
    text, image = fake_openai[0].calls[0]["messages"][0]["content"]
    assert text == {"type": "text", "text": "Read"}
    assert image["image_url"]["url"] == "data:image/jpeg;base64," + base64.b64encode(b"abc").decode()


@pytest.mark.parametrize("content, reason", [(None, "stop"), ("  ", "stop"), ("half a pa", "length")])
def test_empty_or_cut_answer_is_an_error_not_text(fake_openai, monkeypatch, content, reason):
    t = AITranslator("OpenAI GPT", "k", "m")
    choice = type("C", (), {"finish_reason": reason, "message": type("M", (), {"content": content})})
    monkeypatch.setattr(t, "_openai_chat_create", lambda _: type("R", (), {"choices": [choice]}))
    with pytest.raises(RuntimeError):
        t.read_image("Read", b"abc", "image/jpeg")


def test_provider_without_vision_is_refused():
    with pytest.raises(RuntimeError, match="cannot read pictures"):
        AITranslator("Argos Translate", "", "").read_image("Read", b"abc", "image/jpeg")


# --------------------------------------------------------------- post-editing
def post_edit(answer, source="Save {name}\nnow", target="Kayıt {name}\nşimdi"):
    app = type("App", (), {"source_language": "en", "target_language": "tr"})
    ai = type("AI", (), {"_execute_single_prompt": lambda self, p: (answer, {})})()
    return PostEditMode(app, ai).execute({"source_text": source, "target_text": target})


def test_post_edit_returns_one_result_with_its_line_breaks():
    assert post_edit("{NAME} kaydet\nşimdi") == ["{name} kaydet\nşimdi"]


@pytest.mark.parametrize("answer", ["[Error: 401]", "", "Kaydet\nşimdi"])
def test_post_edit_never_offers_an_error_or_a_lost_placeholder(answer):
    with pytest.raises(RuntimeError):
        post_edit(answer)


def test_post_edit_needs_a_translation():
    with pytest.raises(ValueError):
        post_edit("x", target=" ")
