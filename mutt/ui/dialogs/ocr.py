"""File > Read Text from Image or PDF: OCR into a Word file, then open it."""
import os

import wx

from mutt.logic.file_operations import open_source_file
from mutt.logic.ocr import IMAGE_EXTENSIONS, PasswordNeeded, load_pages, read_pages, write_docx
from mutt.ui.ai_vision import make_reader, run_with_progress

_TITLE = "Read Text"


def on_read_text(frame):
    patterns = ";".join(f"*{ext}" for ext in (".pdf",) + IMAGE_EXTENSIONS)
    with wx.FileDialog(frame, "Read Text from Image or PDF", wildcard=f"Images and PDF|{patterns}",
                       style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        path = dlg.GetPath()
    try:
        pages = _load(frame, path)
        if pages is None:
            return
    except Exception as e:
        wx.MessageBox(f"Could not open {os.path.basename(path)}: {e}", "Error", wx.OK | wx.ICON_ERROR)
        return

    to_send = sum(not isinstance(page, str) for page in pages)
    read_image = None
    if to_send:
        reader = make_reader(frame)
        if reader is None:
            return
        translator, where = reader
        read_image = translator.read_image
        rest = len(pages) - to_send
        already = f" The other {rest} already contain text and stay on this computer." if rest else ""
        if wx.MessageBox(f"{to_send} of {len(pages)} pages are pictures, or hold text only AI can read, and will be sent to {where}. "
                         f"Your provider may charge for this.{already}\n\nContinue?",
                         _TITLE, wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
            return

    done, failed = [], []
    finished, _ = run_with_progress(frame, _TITLE, lambda report: read_pages(
        pages, read_image, done, failed, lambda n: report(f"Reading page {n} of {len(pages)}...")))
    done, failed = list(done), list(failed)  # an abandoned request must not add to what gets saved
    problem = "\n".join(([] if finished else ["Cancelled."]) + failed[:5])

    if len(done) == len(failed) or not any(page.strip() for page in done):
        wx.MessageBox(problem or "No text was found.", _TITLE, wx.OK | wx.ICON_INFORMATION)
        return
    summary = f"Read {len(done) - len(failed)} of {len(pages)} pages."
    if problem:
        summary = f"{problem}\n\n{summary} You can still save those."
    if to_send < len(pages):
        summary += " Small pictures on pages that already had text were not read."
    if to_send:
        summary += " AI can misread or invent words, so check names and numbers against the original."
    wx.MessageBox(f"{summary}\n\nNext, choose where to save the text as a Word document.",
                  _TITLE, wx.OK | wx.ICON_INFORMATION)

    out = _save(frame, path, done)
    if out is None:
        return
    question = f"Saved to {out}.\n\nOpen it for translation now?"
    if frame.translated_po_entries:
        question += " Unsaved changes to the document you have open will be lost."
    if wx.MessageBox(question, _TITLE, wx.YES_NO | wx.ICON_QUESTION) == wx.YES:
        try:
            open_source_file(frame, out)
        except Exception as e:
            wx.MessageBox(f"Error loading file: {e}", "Error", wx.OK | wx.ICON_ERROR)


def _load(frame, path):
    """The file's pages, asking for its password until it fits. None if cancelled."""
    password, message = None, f"{os.path.basename(path)} is locked. Password:"
    while True:
        try:
            with wx.BusyCursor():
                return load_pages(path, password)
        except PasswordNeeded:
            if password is not None:
                message = "That password did not open the file. Password:"
        with wx.PasswordEntryDialog(frame, message, _TITLE) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return None
            password = dlg.GetValue()


def _save(frame, source, done):
    """Ask until the text is saved or knowingly discarded: it was paid for."""
    folder, name = os.path.split(os.path.splitext(source)[0])
    while True:
        with wx.FileDialog(frame, "Save Text As", defaultDir=folder, defaultFile=f"{name}_text.docx",
                           wildcard="Word document (*.docx)|*.docx",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                output = dlg.GetPath()
                try:
                    write_docx(done, output)
                    return output
                except Exception as e:
                    wx.MessageBox(f"Could not save: {e}\n\nIf the file is open in Word, close it or pick "
                                  "another name.", "Error", wx.OK | wx.ICON_ERROR)
                    continue
        if wx.MessageBox("The text has not been saved. Discard it?", _TITLE,
                         wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING) == wx.YES:
            return None
