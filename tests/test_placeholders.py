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


def test_line_breaks_and_tags_must_match():
    assert not placeholders_match("Leased-On Owner-Operator", "Şirkete Bağlı Şahıs İş\nletmecisi")
    assert placeholders_match("Line one\nline two", "Satır bir\nsatır iki")
    assert not placeholders_match("<b>Stop</b> now", "Şimdi dur")
    assert placeholders_match("a < b and c > d", "a < b ve c > d")  # comparisons, not tags


def test_recased_placeholder_is_repaired():
    from mutt.logic.placeholders import repair_placeholder_case as fix
    assert fix("{AUTH_HELP} Not removed.", "{auth_help} Kaldırılmadı.") == "{AUTH_HELP} Kaldırılmadı."
    assert fix("<B>Hi</B>", "<b>Selam</b>") == "<B>Selam</B>"
    # Renamed or ambiguous placeholders are not guessed at; the fuzzy check flags them.
    assert fix("{carrier_name} won", "{name} kazandı") == "{name} kazandı"
    assert fix("{Name} {NAME}", "{name}") == "{name}"


def test_llm_answer_is_repaired_and_not_flagged(monkeypatch):
    t = AITranslator("OpenAI GPT", "key", "gpt-4", batch_size=10)
    monkeypatch.setattr(t, "_initialize_client", lambda: None)
    monkeypatch.setattr("ai_translator.time.sleep", lambda *_: None)
    monkeypatch.setattr(t, "_process_batch", lambda msgids, *a, **k: (["{auth_help} Kaldırılmadı."], {}))
    result, _ = t.translate_entries([{"msgid": "{AUTH_HELP} Not removed.", "msgstr": ""}], "en", "tr")
    assert result[0]["msgstr"] == "{AUTH_HELP} Kaldırılmadı."
    assert result[0]["fuzzy"] is False


def test_prompt_demands_exact_placeholders():
    t = AITranslator("OpenAI GPT", "key", "gpt-4")
    prompt = t._build_user_prompt(["{A} b"], "en", "tr", "")
    assert "same upper/lower case" in prompt


def test_argos_answer_is_repaired_and_checked(monkeypatch):
    from mutt.engines import argos_engine
    monkeypatch.setattr(argos_engine, "ARGOS_AVAILABLE", True, raising=False)
    answers = {"{AUTH_HELP} Not removed.": "{auth_help} Kaldırılmadı.", "Stop.": "Dur{x}."}
    monkeypatch.setattr(argos_engine, "translate_text", lambda text, *a, **k: answers[text], raising=False)
    t = AITranslator("Argos Translate", "", "m")
    result, _ = t.translate_entries([{"msgid": "{AUTH_HELP} Not removed.", "msgstr": ""},
                                     {"msgid": "Stop.", "msgstr": ""}], "en", "tr")
    assert result[0]["msgstr"] == "{AUTH_HELP} Kaldırılmadı." and result[0]["fuzzy"] is False
    assert result[1]["fuzzy"] is True
