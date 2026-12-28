"""The bot wears the app's icon: set once per token and photo at the bot's start."""
from chatops import bot


def test_the_bot_wears_the_apps_icon_once_per_token_and_photo(tmp_path):
    sent, answer = [], {"ok": True, "result": True}

    def upload(url, body, content_type):
        sent.append((url, body, content_type))
        return answer
    marks = tmp_path / "telegram-photo"
    assert bot.ensure_photo("7777:synthetic", marks, upload) is True
    url, body, ctype = sent[0]
    assert url.endswith("/setMyProfilePhoto") and ctype.startswith("multipart/form-data; boundary=")
    assert b'"attach://icon"' in body and bot.PHOTO.read_bytes() in body and bot.PHOTO.read_bytes()[:3] == b"\xff\xd8\xff"
    assert bot.ensure_photo("7777:synthetic", marks, upload) is False and len(sent) == 1
    answer["ok"] = False
    assert bot.ensure_photo("8888:other", marks, upload) is False and len(sent) == 2   # asked again next start
