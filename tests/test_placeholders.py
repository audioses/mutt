"""An answer whose placeholders disagree with its source belongs to some other
string (a copied outdated or neighbouring translation): it must stay fuzzy."""
from ai_translator import AITranslator
from mutt.logic.placeholders import placeholders_match


def test_placeholders_match():
    assert placeholders_match("{a} and {b}", "{b} ve {a}")
    assert placeholders_match("{pct}% there", "%{pct} tamam")
    assert placeholders_match("100% done", "yüzde 100 bitti")
    assert placeholders_match("%s of %d", "%d içinde %s")
    assert not placeholders_match("Double tap to signal.", "'Dur' tabelasını ihlal ettiniz{place}.")
    assert not placeholders_match("{x} left", "kaldı")


def test_mismatched_answer_stays_fuzzy(monkeypatch):
    t = AITranslator("OpenAI GPT", "key", "gpt-4", batch_size=10)
    monkeypatch.setattr(t, "_initialize_client", lambda: None)
    monkeypatch.setattr("ai_translator.time.sleep", lambda *_: None)
    answers = {"Double tap to signal.": "'Dur' tabelasını ihlal ettiniz{place}.",
               "{n} miles": "{n} mil"}
    monkeypatch.setattr(t, "_process_batch",
                        lambda msgids, *a, **k: ([answers[m] for m in msgids], {}))
    entries = [{"msgid": "Double tap to signal.", "msgstr": "old", "fuzzy": True},
               {"msgid": "{n} miles", "msgstr": "", "fuzzy": False}]
    result, _ = t.translate_entries(entries, "en", "tr")
    assert result[0]["fuzzy"] is True
    assert result[1] == {"msgid": "{n} miles", "msgstr": "{n} mil", "fuzzy": False}
