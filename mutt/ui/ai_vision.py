"""Shared by the dialogs that send pictures to the AI model."""
import threading

import wx

from ai_translator import AITranslator


def make_reader(frame):
    """(translator, spoken description of where pictures go), or ``None``
    after telling the user why the current provider can't do it."""
    provider = frame.config.get("last_provider")
    settings = frame.config.get("providers", {}).get(provider, {})
    if provider not in AITranslator.VISION_PROVIDERS or not settings.get("api_model"):
        wx.MessageBox(
            "Reading pictures needs an AI model that can see. In Settings, API Settings, choose "
            f"{', '.join(AITranslator.VISION_PROVIDERS[:-1])} or {AITranslator.VISION_PROVIDERS[-1]}.\n\n"
            "To keep pictures on this computer, run a vision model in Ollama or LM Studio and use the "
            "custom provider.", "AI needed", wx.OK | wx.ICON_INFORMATION)
        return None
    where = settings.get("base_url") if provider.startswith("Custom") else provider
    return (AITranslator(provider, settings.get("api_key"), settings.get("api_model"), extra_settings=settings),
            f"{where}, model {settings['api_model']}")


def run_with_progress(parent, title, work):
    """Run ``work(report)`` off the UI thread behind a cancellable dialog.

    Returns (finished, result). ``finished`` is False when the user cancelled:
    the request in flight is abandoned, and ``report`` raises in the worker so
    that it sends no further ones.
    """
    state = {"message": "Starting...", "cancelled": False}

    def report(message):
        if state["cancelled"]:
            raise InterruptedError("cancelled")
        state["message"] = message

    def target():
        try:
            state["result"] = work(report)
        except Exception as exc:  # noqa: BLE001 - re-raised on the UI thread
            state["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    # Not wx.ProgressDialog: the native one crashes wxPython 4.2 when used repeatedly.
    dialog = wx.GenericProgressDialog(title, state["message"], parent=parent,
                                      style=wx.PD_APP_MODAL | wx.PD_CAN_ABORT | wx.PD_ELAPSED_TIME)
    try:
        thread.start()
        while thread.is_alive():
            if not dialog.Pulse(state["message"])[0]:
                state["cancelled"] = True
                return False, None
            thread.join(0.1)
    finally:
        dialog.Destroy()
    if "error" in state:
        raise state["error"]
    return True, state["result"]
