"""Closing the Find dialog must not wipe what was typed in it."""
import pytest

wx = pytest.importorskip("wx")

from mutt.ui.dialogs.search import SearchDialog


@pytest.fixture(scope="module")
def app():
    return wx.App(False)


def test_text_and_scope_survive_close_and_reopen(app):
    frame = wx.Frame(None)
    try:
        dlg = SearchDialog(frame)
        frame.search_dialog = dlg
        dlg.Show()
        dlg.search_text.SetValue("rozet")
        dlg.scope_radio.SetSelection(2)

        dlg.Close()
        assert not dlg.IsShown()
        assert frame.search_dialog is dlg  # the frame reuses it on the next Find

        dlg.reopen()
        assert dlg.IsShown()
        assert dlg.search_text.GetValue() == "rozet"
        assert dlg.scope_radio.GetSelection() == 2
    finally:
        frame.Destroy()


def test_closing_the_app_destroys_the_hidden_dialog(app):
    """A hidden Find dialog left alive kept MainLoop running after the app closed."""
    from mutt.app import MainFrame

    class _Stub:
        autosave_manager = None
        logger = None

    class _Event:
        skipped = False

        def Skip(self):
            self.skipped = True

    frame = wx.Frame(None)
    try:
        stub = _Stub()
        stub.search_dialog = SearchDialog(frame)
        stub.search_dialog.Close()  # hidden, still alive
        dlg = stub.search_dialog
        destroyed = []
        real_destroy = dlg.Destroy
        dlg.Destroy = lambda: destroyed.append(True) or real_destroy()
        event = _Event()
        MainFrame.on_close_frame(stub, event)
        assert destroyed  # destroyed, not merely hidden
        assert stub.search_dialog is None
        assert event.skipped
    finally:
        frame.Destroy()
