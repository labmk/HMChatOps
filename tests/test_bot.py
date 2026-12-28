"""The poller's gates, keyboard and pickers, with Telegram replaced by a list."""
import json

import pytest

from chatops import bot, plugins


@pytest.fixture
def tg(world):
    sent = []
    b = bot.Bot("123456789:" + "B" * 35, post=lambda m, d, timeout=30: sent.append((m, d)) or {"ok": True})
    return b, sent


def msg(text, chat="-1001", sender="42"):
    return {"update_id": 1, "message": {"chat": {"id": int(chat)}, "from": {"id": int(sender)}, "text": text}}


def test_the_ops_chat_and_the_operator_only(tg):
    b, sent = tg
    b.update(msg("/pods", chat="-1009"))
    assert not sent                                    # another chat: ignored, logged
    b.update(msg("/pods", chat="-1002"))
    assert not sent                                    # the dev chat: ignored quietly
    b.update(msg("/pods", sender="7"))
    assert len(sent) == 1 and "not authorised" in sent[0][1]["text"]
    b.update(msg("/pods"))
    assert "hmtree" in sent[-1][1]["text"] and sent[-1][1]["chat_id"] == "-1001"
    n = len(sent)
    plugins.put(tg_chat="")
    b.update(msg("/pods"))
    assert len(sent) == n                              # no ops chat set: nothing runs


def test_menus_and_the_keyboard_as_a_json_string(tg):
    b, sent = tg
    b.update(msg("📦 Pods"))
    markup = json.loads(sent[-1][1]["reply_markup"])
    assert ["/pods", "/logs"] in markup["keyboard"] and b.menu == "📦 Pods"
    b.update(msg(bot.MAIN))
    assert b.menu == "main"


def test_a_bare_app_verb_pops_a_picker(tg):
    b, sent = tg
    b.update(msg("/restart"))
    rows = json.loads(sent[-1][1]["reply_markup"])["keyboard"]
    assert ["/restart grafana", "/restart hmtree"] in rows


def test_a_warning_button_offers_a_token(tg):
    b, sent = tg
    b.update(msg("⚠ /stop hmtree"))
    assert "/confirm " in sent[-1][1]["text"] and b.pending


def test_curly_quotes_from_a_phone_still_group(tg, monkeypatch):
    b, _ = tg
    seen = []
    monkeypatch.setattr(b, "ask", lambda verb, args, who, token=None: seen.append(args) or {"out": "x"})
    b.update(msg("/backlog add HMC “two words” --verify ‘true’"))
    assert seen[-1] == ["add", "HMC", "two words", "--verify", "true"]


def test_the_session_picker_uses_names_stop_takes(tg, agents):
    b, sent = tg
    b.update(msg("/claude stop"))
    rows = json.loads(sent[-1][1]["reply_markup"])["keyboard"]
    assert ["/claude stop ops"] in rows and ["/claude stop all"] in rows
    assert "working" in sent[-1][1]["text"]                  # which one is busy, above the buttons


def test_the_agents_menu_shows_what_the_host_offers(tg, world, agents):
    b, sent = tg
    _, listing = agents
    b.update(msg("🤖 Agents"))
    rows = json.loads(sent[-1][1]["reply_markup"])["keyboard"]
    assert ["/codex stop"] in rows and ["/claude session", "/claude list"] in rows
    listing["providers"] = listing["providers"][:1]
    b.update(msg("🤖 Agents"))
    rows = json.loads(sent[-1][1]["reply_markup"])["keyboard"]
    assert ["/claude stop"] in rows and not any("/codex" in k for r in rows for k in r)
    listing.update(available=False, providers=[])
    b.update(msg("🤖 Agents"))
    assert "No agent sessions on this host" in sent[-1][1]["text"]
    assert json.loads(sent[-1][1]["reply_markup"])["keyboard"][0] == ["/backlog"]


def test_a_reply_leaves_no_token(tg, monkeypatch):
    b, sent = tg
    monkeypatch.setattr(b, "ask", lambda *a, **k: {"out": "oops 123456789:" + "C" * 35})
    b.update(msg("/status"))
    assert "C" * 35 not in sent[-1][1]["text"]
