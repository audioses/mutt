"""Pictures in Word files: found everywhere, really removed, never lost by accident."""
import io
import zipfile

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.shared import Inches
from PIL import Image

from format_handlers.office.docx_handler import DocxHandler
from mutt.logic.doc_images import WordImages

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
      'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup" '
      'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"')


def png(color="red"):
    out = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(out, "PNG")
    out.seek(0)
    return out


def pic_xml(rid, alt=""):
    return (f'<pic:pic><pic:nvPicPr><pic:cNvPr id="9" name="p" descr="{alt}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/></pic:blipFill><pic:spPr/></pic:pic>')


def drawing(content, uri):
    return (f'<w:drawing><wp:inline><wp:extent cx="1" cy="1"/><wp:docPr id="7" name="d"/><a:graphic>'
            f'<a:graphicData uri="{uri}">{content}</a:graphicData></a:graphic></wp:inline></w:drawing>')


def add_run_xml(paragraph, inner):
    paragraph._p.append(parse_xml(f"<w:r {NS}>{inner}</w:r>"))


def rid_for(doc, color):
    return doc.part.get_or_add_image(png(color))[0]


def saved(tmp_path, doc, name="in.docx"):
    path = tmp_path / name
    doc.save(str(path))
    return path


def media(path):
    with zipfile.ZipFile(path) as zf:
        return [n for n in zf.namelist() if "/media/" in n or "thumbnail" in n]


def scrub(path, tmp_path):
    images = WordImages(path)
    images.remove(*images.images())
    out = tmp_path / "out.docx"
    images.save(out)
    assert WordImages(out).images() == []
    Document(str(out))  # still a document
    return out


def test_lists_place_nearby_text_and_alt(tmp_path):
    doc = Document()
    doc.add_paragraph("Quarterly sales")
    doc.add_paragraph().add_run().add_picture(png(), width=Inches(1))
    doc.sections[0].header.paragraphs[0].add_run().add_picture(png("blue"))
    images = WordImages(saved(tmp_path, doc)).images()
    assert [(i.place, i.near, i.alt, i.kind) for i in images] == [
        ("body", "Quarterly sales", "", "png"), ("header", "", "", "png")]
    assert images[0].label() == 'png in body, no alt text, near "Quarterly sales"'
    assert images[0].blob == png().getvalue()


def test_remove_deletes_the_bytes_and_the_preview_but_no_text(tmp_path):
    doc = Document()
    p = doc.add_paragraph("before ")
    p.add_run().add_picture(png())
    p.add_run(" after")
    doc.add_table(1, 1).cell(0, 0).paragraphs[0].add_run().add_picture(png("green"))
    doc.sections[0].footer.paragraphs[0].add_run().add_picture(png("blue"))
    path = saved(tmp_path, doc)
    assert len(media(path)) >= 3
    out = scrub(path, tmp_path)
    assert media(out) == []
    assert Document(str(out)).paragraphs[0].text == "before  after"
    assert len(Document(str(out)).paragraphs) == len(Document(str(path)).paragraphs)


def test_shared_picture_survives_until_its_last_use_goes(tmp_path):
    doc = Document()
    doc.add_picture(png())
    doc.add_picture(png())
    path = saved(tmp_path, doc)
    images = WordImages(path)
    images.remove(images.images()[0])
    out = tmp_path / "one.docx"
    images.save(out)
    left = WordImages(out).images()
    assert len(left) == 1 and left[0].blob == png().getvalue()


def test_text_box_with_picture_and_old_format_copy_is_one_picture_and_keeps_text(tmp_path):
    doc = Document()
    rid, old = rid_for(doc, "red"), rid_for(doc, "blue")
    inner = drawing(pic_xml(rid), "http://schemas.openxmlformats.org/drawingml/2006/picture")
    box = (f"<wps:wsp><wps:spPr/><wps:txbx><w:txbxContent><w:p><w:r><w:t>Boxed</w:t></w:r><w:r>{inner}</w:r></w:p>"
           "</w:txbxContent></wps:txbx></wps:wsp>")
    add_run_xml(doc.add_paragraph("Anchor"), (
        f'<mc:AlternateContent><mc:Choice Requires="wps">'
        f'{drawing(box, "http://schemas.microsoft.com/office/word/2010/wordprocessingShape")}</mc:Choice>'
        f'<mc:Fallback><w:pict><v:shape><v:imagedata r:id="{old}"/></v:shape></w:pict></mc:Fallback>'
        "</mc:AlternateContent>"))
    path = saved(tmp_path, doc)
    images = WordImages(path).images()
    assert len(images) == 1 and images[0].near == "Boxed"
    out = scrub(path, tmp_path)
    assert media(out) == []
    assert "Boxed" in zipfile.ZipFile(out).read("word/document.xml").decode()


def test_picture_group_loses_one_member_at_a_time(tmp_path):
    doc = Document()
    pics = pic_xml(rid_for(doc, "red"), "first") + pic_xml(rid_for(doc, "blue"), "second")
    add_run_xml(doc.add_paragraph(), drawing(
        f"<wpg:wgp>{pics}</wpg:wgp>", "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"))
    images = WordImages(saved(tmp_path, doc))
    assert [i.alt for i in images.images()] == ["first", "second"]
    images.remove(images.images()[0])
    assert [i.alt for i in images.images()] == ["second"]


def test_picture_filled_shape_and_vml_and_ink(tmp_path):
    doc = Document()
    red, blue, ink = (rid_for(doc, c) for c in ("red", "blue", "black"))
    add_run_xml(doc.add_paragraph("a"), drawing(
        f'<wps:wsp><wps:spPr><a:blipFill><a:blip r:embed="{red}"/></a:blipFill></wps:spPr><wps:bodyPr/></wps:wsp>',
        "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"))
    add_run_xml(doc.add_paragraph("b"), (
        f'<w:pict><v:shapetype id="t"/><v:shape alt="Watermark"><v:imagedata r:id="{blue}"/></v:shape></w:pict>'))
    add_run_xml(doc.add_paragraph("c"), (
        '<mc:AlternateContent><mc:Choice Requires="wpi"><w:drawing><wp:inline><wp:docPr id="3" name="ink"/>'
        f'</wp:inline></w:drawing></mc:Choice><mc:Fallback>'
        f'{drawing(pic_xml(ink), "http://schemas.openxmlformats.org/drawingml/2006/picture")}'
        "</mc:Fallback></mc:AlternateContent>"))
    path = saved(tmp_path, doc)
    images = WordImages(path)
    assert [i.near for i in images.images()] == ["a", "b", "c"]
    assert images.images()[1].alt == "Watermark"
    images.set_alt(images.images()[0], "Filled")
    assert images.images()[0].alt == "Filled"
    out = scrub(path, tmp_path)
    assert media(out) == []
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert "w:pict" not in xml and "AlternateContent" not in xml.split("<w:body>")[1]


def test_alt_text_is_saved_on_one_line_and_escaped(tmp_path):
    doc = Document()
    doc.add_picture(png())
    images = WordImages(saved(tmp_path, doc))
    images.set_alt(images.images()[0], 'Bir "kedi" & <köpek>\nparkta')
    images.save(tmp_path / "alt.docx")
    assert WordImages(tmp_path / "alt.docx").images()[0].alt == 'Bir "kedi" & <köpek> parkta'


def test_failed_save_keeps_the_existing_file(tmp_path, monkeypatch):
    doc = Document()
    doc.add_picture(png())
    path = saved(tmp_path, doc)
    before = path.read_bytes()
    images = WordImages(path)
    monkeypatch.setattr(images._package, "save", lambda _: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        images.save(path)
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["in.docx"]


def test_not_a_word_file(tmp_path):
    (tmp_path / "x.docx").write_text("nope")
    with pytest.raises(Exception):
        WordImages(tmp_path / "x.docx")


# ------------------------------------------------- translating around pictures
def translate(tmp_path, doc, targets):
    handler, path = DocxHandler(), saved(tmp_path, doc)
    units = handler.load(path)
    for unit in units:
        unit.target = targets.get(unit.source, "")
    out = tmp_path / "translated.docx"
    handler.save(units, out, source_path=path)
    return Document(str(out))


def add_link(paragraph, text):
    rid = paragraph.part.relate_to("https://example.com", "http://schemas.openxmlformats.org/officeDocument/"
                                   "2006/relationships/hyperlink", is_external=True)
    paragraph._p.append(parse_xml(f'<w:hyperlink {NS} r:id="{rid}"><w:r><w:t>{text}</w:t></w:r></w:hyperlink>'))


def test_translation_keeps_a_picture_that_sits_in_the_text(tmp_path):
    doc = Document()
    p = doc.add_paragraph("before ")
    run = p.add_run("middle")
    run.add_picture(png())
    p.add_run(" after")
    out = translate(tmp_path, doc, {"before middle after": "önce\torta\nsonra"})
    assert out.paragraphs[0].text == "önce\torta\nsonra"
    assert len(out.element.xpath("//w:drawing")) == 1


@pytest.mark.parametrize("target, linked", [
    ("bunu example.com adresinde gör", "example.com"),        # kept on its words
    ("example.com sitesinde", "example.com"),                 # now first
    ("bunu orada gör", "bunu orada gör"),                     # words gone: the paragraph links
])
def test_link_text_is_neither_duplicated_nor_lost(tmp_path, target, linked):
    doc = Document()
    p = doc.add_paragraph("see ")
    add_link(p, "example.com")
    p.add_run(" now")
    out = translate(tmp_path, doc, {"see example.com now": target})
    assert out.paragraphs[0].text == target
    assert [h.text for h in out.paragraphs[0].hyperlinks] == [linked]


def test_untranslated_paragraph_keeps_its_formatting(tmp_path):
    doc = Document()
    p = doc.add_paragraph("plain ")
    p.add_run("bold").bold = True
    out = translate(tmp_path, doc, {})
    assert [(r.text, r.bold) for r in out.paragraphs[0].runs] == [("plain ", None), ("bold", True)]


def test_tables_load_in_reading_order(tmp_path):
    doc = Document()
    doc.add_paragraph("one")
    doc.add_table(1, 1).cell(0, 0).text = "two"
    doc.add_paragraph("three")
    units = DocxHandler().load(saved(tmp_path, doc))
    assert [(u.id, u.source) for u in units] == [("p0", "one"), ("t0.r0.c0.p0", "two"), ("p1", "three")]


def test_merged_cell_is_one_entry(tmp_path):
    doc = Document()
    table = doc.add_table(1, 3)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "wide"
    table.cell(0, 2).text = "narrow"
    assert [u.source for u in DocxHandler().load(saved(tmp_path, doc))] == ["wide", "narrow"]


def test_picture_files_it_cannot_list_are_counted(tmp_path):
    doc = Document()
    doc.add_picture(png())
    rid = rid_for(doc, "blue")
    add_run_xml(doc.add_paragraph(), f'<w:pict><v:rect><v:fill r:id="{rid}"/></v:rect></w:pict>')
    images = WordImages(saved(tmp_path, doc))
    images.remove(*images.images())
    assert images.images() == [] and images.leftover_count() == 1


def test_empty_link_does_not_block_saving(tmp_path):
    doc = Document()
    p = doc.add_paragraph("see ")
    add_link(p, "")
    assert translate(tmp_path, doc, {"see ": "gör"}).paragraphs[0].text == "gör"
