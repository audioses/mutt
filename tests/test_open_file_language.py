"""Opening a file fills the Target field from the file itself.

A translator re-typed "tr" on every open although the PO header already said
``Language: tr``. This drives the real File > Open handler with the dialog
stubbed out.
"""
import pytest

wx = pytest.importorskip("wx")

from format_handlers.base.manager import FormatManager
from mutt.logic import file_operations


class _Dialog:
    path = ""

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ShowModal(self):
        return wx.ID_OK

    def GetPath(self):
        return self.path


class _Frame:
    def __init__(self):
        self.format_manager = FormatManager()
        self.format_manager.registry.auto_discover()
        self.source_language = "en"
        self.target_language = "es"
        self.shown = False

    def show_translation_interface(self):
        self.shown = True


def _open(monkeypatch, path, handler=file_operations.on_open_file):
    _Dialog.path = str(path)
    monkeypatch.setattr(file_operations.wx, "FileDialog", _Dialog)
    monkeypatch.setattr(file_operations.wx, "MessageBox", lambda *a, **k: pytest.fail(f"error box: {a}"))
    frame = _Frame()
    handler(frame, None)
    assert frame.shown
    return frame


@pytest.mark.parametrize("handler", [file_operations.on_open_file, file_operations.on_open_project])
def test_language_header_sets_the_target(monkeypatch, tmp_path, handler):
    path = tmp_path / "tr.po"
    path.write_text('msgid ""\nmsgstr ""\n"Language: tr\\n"\n\nmsgid "road"\nmsgstr "yol"\n', encoding="utf-8")
    frame = _open(monkeypatch, path, handler)
    assert frame.target_language == "tr"
    assert frame.source_language == "en"


def test_file_without_a_language_keeps_the_current_target(monkeypatch, tmp_path):
    path = tmp_path / "bare.po"
    path.write_text('msgid "road"\nmsgstr ""\n', encoding="utf-8")
    assert _open(monkeypatch, path).target_language == "es"
