"""Tools > Pictures in a Word Document: hear, describe and remove them."""
import os

import wx

from mutt.logic.doc_images import WORD_EXTENSIONS, WordImages
from mutt.logic.ocr import OCR_PROMPT, alt_text_prompt, encode_image
from mutt.ui.ai_vision import make_reader, run_with_progress


def on_word_images(frame):
    current = next((p for p in (frame.last_save_path, frame.po_file_path)
                    if p and p.lower().endswith(WORD_EXTENSIONS)), "")
    pattern = ";".join(f"*{ext}" for ext in WORD_EXTENSIONS)
    with wx.FileDialog(frame, "Choose a Word Document", defaultDir=os.path.dirname(current),
                       defaultFile=os.path.basename(current), wildcard=f"Word documents|{pattern}",
                       style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
        if dlg.ShowModal() != wx.ID_OK:
            return
        path = dlg.GetPath()
    try:
        document = WordImages(path)
        count = len(document.images())
    except Exception as e:
        wx.MessageBox(f"Could not open {os.path.basename(path)}: {e}", "Error", wx.OK | wx.ICON_ERROR)
        return
    if not count:
        wx.MessageBox(leftover_note(document) or f"{os.path.basename(path)} has no pictures.",
                      "Pictures", wx.OK | wx.ICON_INFORMATION)
        return
    with WordImagesDialog(frame, document, path) as dlg:
        dlg.ShowModal()


def leftover_note(document):
    """What to tell the user about pictures this dialog can't list, or ``""``."""
    left = document.leftover_count()
    return left and (f"{left} picture files remain in the document that MUTT cannot remove. They belong to list "
                     "bullets, SmartArt, charts, embedded objects or a background.") or ""


class WordImagesDialog(wx.Dialog):
    """Every change is spoken by the control that has focus afterwards: the
    list item, whose text carries the new alt text and position."""

    def __init__(self, frame, document, path):
        super().__init__(frame, title=f"Pictures in {os.path.basename(path)}", size=(640, 480),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.frame, self.document, self.path = frame, document, path
        self.changed = False
        self.reader = None

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="Pictures (charts and drawn shapes are not listed):"), 0, wx.ALL, 5)
        self.list = wx.ListBox(self)
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 5)
        buttons = wx.WrapSizer(wx.HORIZONTAL)
        for label, handler in (
            ("&Remove Picture (Del)", self.on_remove),
            ("Remove A&ll...", self.on_remove_all),
            ("&Edit Alt Text...", self.on_edit_alt),
            ("&Describe with AI...", self.on_describe),
            ("Read &Text in Picture...", self.on_read),
            ("&Save As...", self.on_save),
        ):
            button = wx.Button(self, label=label)
            button.Bind(wx.EVT_BUTTON, handler)
            buttons.Add(button, 0, wx.ALL, 5)
        buttons.Add(wx.Button(self, wx.ID_CANCEL, "Close"), 0, wx.ALL, 5)
        sizer.Add(buttons, 0, wx.EXPAND)
        self.SetSizer(sizer)

        self.list.Bind(wx.EVT_KEY_DOWN, self.on_list_key)
        self.Bind(wx.EVT_BUTTON, self.on_close, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.refresh(0)

    def refresh(self, selection):
        self.images = self.document.images()
        total = len(self.images)
        self.list.Set([f"{n} of {total}: {image.label()}" for n, image in enumerate(self.images, 1)]
                      or ["No pictures left. Use Save As to keep the result."])
        self.list.SetSelection(max(0, min(selection, total - 1)))
        self.list.SetFocus()
        note = self.changed and not total and leftover_note(self.document)
        if note:
            wx.MessageBox(note, "Pictures", wx.OK | wx.ICON_WARNING, self)

    def selected(self):
        if not self.images:
            wx.MessageBox("There are no pictures left.", "Pictures", wx.OK | wx.ICON_INFORMATION, self)
            return None
        return self.images[max(0, self.list.GetSelection())]

    def on_list_key(self, event):
        if event.GetKeyCode() == wx.WXK_DELETE:
            self.on_remove(event)
        else:
            event.Skip()

    def on_remove(self, event):
        image = self.selected()
        if image:
            index = self.list.GetSelection()
            self.document.remove(image)
            self.changed = True
            self.refresh(index)

    def on_remove_all(self, event):
        if not self.selected():
            return
        total = len(self.images)
        if wx.MessageBox(f"Remove all {total} pictures? Your original file does not change until you save over it.",
                         "Remove All", wx.YES_NO | wx.ICON_QUESTION, self) != wx.YES:
            return
        self.document.remove(*self.images)
        self.changed = True
        self.refresh(0)

    def on_edit_alt(self, event):
        image = self.selected()
        if image:
            self.ask_alt(image, image.alt, "Alt text:")

    def ask_alt(self, image, text, prompt):
        index = self.list.GetSelection()
        with wx.TextEntryDialog(self, prompt, "Alt Text", text) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            try:
                self.document.set_alt(image, dlg.GetValue())
            except ValueError as e:
                wx.MessageBox(str(e), "Alt Text", wx.OK | wx.ICON_INFORMATION, self)
                return
        self.changed = True
        self.refresh(index)

    def on_describe(self, event):
        image = self.selected()
        text = image and self.ask_ai(image, alt_text_prompt(image.near))
        if text:
            self.ask_alt(image, " ".join(text.split()), "Suggested by AI, which can be wrong. OK uses it as alt text:")

    def on_read(self, event):
        image = self.selected()
        text = image and self.ask_ai(image, OCR_PROMPT)
        if text:
            with TextDialog(self, "Text in Picture", text) as dlg:
                dlg.ShowModal()

    def ask_ai(self, image, prompt):
        if image.blob is None:
            wx.MessageBox("This picture is only linked, so the document does not contain it.", "Pictures",
                          wx.OK | wx.ICON_INFORMATION, self)
            return None
        if self.reader is None:
            reader = make_reader(self.frame)
            if reader is None or wx.MessageBox(
                    f"Pictures you ask about, and for a description a few words of the text next to them, will be "
                    f"sent to {reader[1]}. Continue?", "Send Picture",
                    wx.YES_NO | wx.ICON_QUESTION, self) != wx.YES:
                return None
            self.reader = reader[0]
        try:
            return run_with_progress(self, "Looking at Picture", lambda report: self.reader.read_image(
                prompt, *encode_image(image.blob)))[1]
        except Exception as e:
            wx.MessageBox(f"The picture could not be read: {e}", "Error", wx.OK | wx.ICON_ERROR, self)
            return None

    def on_save(self, event):
        base, ext = os.path.splitext(self.path)
        # The file type stays the same: a macro file renamed .docx won't open.
        with wx.FileDialog(self, "Save Document As", defaultDir=os.path.dirname(base),
                           defaultFile=f"{os.path.basename(base)}_edited{ext}", wildcard=f"Word (*{ext})|*{ext}",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return False
            output = dlg.GetPath()
        try:
            self.document.save(output)
        except Exception as e:
            wx.MessageBox(f"Could not save: {e}\n\nIf the file is open in Word, close it or pick another name.",
                          "Error", wx.OK | wx.ICON_ERROR, self)
            return False
        self.changed = False
        note = ""
        opened = [os.path.normcase(p) for p in (self.frame.last_save_path, self.frame.po_file_path) if p]
        if os.path.normcase(self.path) in opened:
            # Saving the translation rebuilds it from its source file, which
            # would bring the pictures back. Paragraph numbers are unchanged,
            # so the edited file can take the source's place.
            self.frame.po_file_path = output
            note = "\n\nThe translation you have open now uses this version, so saving it keeps these changes."
        self.path = output
        wx.MessageBox(f"Saved to: {output}{note}", "Success", wx.OK | wx.ICON_INFORMATION, self)
        return True

    def on_close(self, event):
        if self.changed:
            answer = wx.MessageBox("Save your changes to the document?", "Pictures",
                                   wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, self)
            if answer == wx.CANCEL or (answer == wx.YES and not self.on_save(None)):
                return
        self.EndModal(wx.ID_CANCEL)


class TextDialog(wx.Dialog):
    """Read-only text a screen reader can walk through and copy."""

    def __init__(self, parent, title, text):
        super().__init__(parent, title=title, size=(560, 400), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer = wx.BoxSizer(wx.VERTICAL)
        ctrl = wx.TextCtrl(self, value=text, style=wx.TE_MULTILINE | wx.TE_READONLY)
        sizer.Add(ctrl, 1, wx.EXPAND | wx.ALL, 10)
        sizer.Add(wx.Button(self, wx.ID_CANCEL, "Close"), 0, wx.ALIGN_CENTER | wx.ALL, 10)
        self.SetSizer(sizer)
        ctrl.SetFocus()
