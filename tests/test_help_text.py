from bot.services.help_text import CANCEL_DONE_TEXT, CANCEL_NOTHING_TEXT, HELP_TEXT


def test_help_lists_all_commands():
    for command in ("/start", "/help", "/track", "/artist", "/cancel"):
        assert command in HELP_TEXT


def test_help_describes_features_and_fits_telegram_limit():
    assert "ссылк" in HELP_TEXT
    assert "поиск" in HELP_TEXT.lower() or "искать" in HELP_TEXT
    assert len(HELP_TEXT) < 4096


def test_cancel_texts_tell_how_to_continue():
    assert CANCEL_DONE_TEXT != CANCEL_NOTHING_TEXT
    assert "название трека" in CANCEL_DONE_TEXT
    assert "название трека" in CANCEL_NOTHING_TEXT
