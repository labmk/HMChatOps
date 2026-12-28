"""The Plugins in the app's menu: the values the app keeps, the bot reading them, and
the menu routes HMC calls with its governor token."""
import hashlib
import hmac
import json
import stat

import hmcontract
from conftest import VALUES, auth
from hmc import AUD, JWKS, token

from chatops import bot, plugins, runtime, settings
from chatops.main import create_app

GOV = {"Authorization": "Bearer " + token("hmc", None), "X-HM-Actor": "mikolas"}
JSON = {"Content-Type": "application/json"}
KEYS = {"tg_chat", "tg_user", "tg_dev_chat", "prometheus", "ha_api", "forge_api", "forge_owner"}


def say(sent, chat, sender, text="/pods"):
    return {"update_id": len(sent) + 1, "message": {"chat": {"id": chat}, "from": {"id": sender}, "text": text}}


def a_bot(sent):
    return bot.Bot("123456789:" + "B" * 35, post=lambda m, d, timeout=30: sent.append((m, d)) or {"ok": True})


# --- the file --------------------------------------------------------------------

def test_the_file_is_private_and_holds_only_plugin_values(tmp_path):
    assert stat.S_IMODE((tmp_path / plugins.FILE).stat().st_mode) == 0o600
    assert set(json.loads((tmp_path / plugins.FILE).read_text())["values"]) == KEYS


# --- the bot reads the plugin values --------------------------------------------

def test_the_bot_follows_a_change_in_plugins(world):
    sent = []
    b = a_bot(sent)
    b.update(say(sent, -1001, 42))
    assert "hmtree" in sent[-1][1]["text"]
    plugins.put(tg_user="7")                                     # the admin changed the operator in Plugins
    b.update(say(sent, -1001, 42))
    assert "not authorised" in sent[-1][1]["text"]
    b.update(say(sent, -1001, 7))
    assert "hmtree" in sent[-1][1]["text"]
    plugins.put(tg_chat="-5")                                    # and the ops chat: the old one is ignored
    n = len(sent)
    b.update(say(sent, -1001, 7))
    assert len(sent) == n


def test_the_bot_reads_the_services_it_queries_from_plugins(world):
    runtime.use({})
    world.on("GET", "prom.local:9091", "/api/v1/alerts", body={"data": {"alerts": []}})
    plugins.put(prometheus="")
    ctx = bot.verbs.context(settings.values(), {})
    assert ctx.prom is None
    plugins.put(prometheus=VALUES["prometheus"])
    assert bot.verbs.context(settings.values(), {}).prom is not None


def test_the_sidecar_reads_the_file_of_the_data_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("HMCHATOPS_DATA", str(tmp_path))
    monkeypatch.setenv("HMCHATOPS_TG_TOKEN", "123456789:" + "B" * 35)
    monkeypatch.setattr(runtime, "start", lambda: None)
    monkeypatch.setattr(runtime, "wait_copied", lambda s: True)
    seen = []
    monkeypatch.setattr(bot.Bot, "run", lambda self: seen.append(self.cfg()["tg_user"]))
    plugins.use(None)
    runtime.use({})
    bot.main()
    assert seen == ["42"]


# --- the menu --------------------------------------------------------------------

def test_the_menu_is_valid_and_places_plugins(client):
    body = client.get("/api/menu", headers=GOV).json()
    assert hmcontract.app_menu_errors(body) == []
    top = body["children"]
    assert [n["id"] for n in top] == ["plugins"] and top[0]["place"] == "plugins"
    ids = []
    def walk(n):
        ids.append(n["id"])
        for c in n.get("children", []):
            walk(c)
    walk(top[0])
    assert ids == ["plugins", "plugins/telegram", "plugins/telegram/state", "plugins/telegram/settings",
                   "plugins/addresses", "plugins/addresses/state", "plugins/addresses/settings"]


def test_the_menu_takes_the_governors_token_only(client):
    assert client.get("/api/menu").status_code == 401
    assert client.get("/api/menu", headers=auth("mikolas")).status_code == 403          # an admin's own token
    assert client.post("/api/menu/plugins/telegram/settings", headers=auth("mikolas") | JSON, json={}).status_code == 403
    assert client.post("/api/menu/plugins/telegram/settings", json={}).status_code == 401
    assert client.get("/api/menu/plugins/telegram", headers=GOV).status_code == 200


def test_the_facts_say_what_is_set_never_a_value(client, monkeypatch):
    monkeypatch.setenv("HMCHATOPS_TG_TOKEN", "123456789:" + "B" * 35)
    monkeypatch.setenv("HMCHATOPS_HA_TOKEN", "ha-value-0123456789")
    monkeypatch.delenv("HMCHATOPS_FORGE_TOKEN", raising=False)
    tg = client.get("/api/menu/plugins/telegram", headers=GOV).json()["values"]
    ad = client.get("/api/menu/plugins/addresses", headers=GOV).json()["values"]
    assert tg == {"bot": "polling", "ops": "set", "operator": "set", "dev": "its own chat"}
    assert ad["ha"] == "address set, token set" and ad["forge"].endswith("token not set")
    text = json.dumps([tg, ad])
    for secret in ("1001", "42", "prom.local", "ha-value", "BBBB"):
        assert secret not in text


def test_the_forms_read_what_the_bot_reads(client):
    assert client.get("/api/menu/plugins/telegram/settings", headers=GOV).json() == {
        "values": {"tg_chat": "-1001", "tg_user": "42", "tg_dev_chat": "-1002"}}
    assert client.get("/api/menu/plugins/addresses/settings", headers=GOV).json()["values"] == {
        "prometheus": VALUES["prometheus"], "ha_api": VALUES["ha_api"], "forge_api": VALUES["forge_api"],
        "forge_owner": "mikolas"}


def test_a_form_saves_into_the_app_and_the_bot_uses_it(client):
    r = client.post("/api/menu/plugins/telegram/settings", headers=GOV | JSON,
                    json={"tg_chat": "-1009", "tg_user": "8", "tg_dev_chat": ""})
    assert r.status_code == 200 and r.json()["ok"]
    assert settings.value("tg_chat") == "-1009" and settings.value("tg_user") == "8"
    assert settings.value("tg_dev_chat") == ""                    # emptied: the feed shares the ops chat
    assert client.get("/api/menu/plugins/telegram/settings", headers=GOV).json()["values"]["tg_chat"] == "-1009"
    # the other plugin's values are kept
    r = client.post("/api/menu/plugins/addresses/settings", headers=GOV | JSON,
                    json={"prometheus": "https://prom.example:9091", "forge_owner": "someone"})
    assert r.status_code == 200
    assert settings.value("prometheus") == "https://prom.example:9091" and settings.value("ha_api") == ""
    assert settings.value("tg_chat") == "-1009" and settings.value("forge_owner") == "someone"


def test_the_feed_goes_where_plugins_say(tmp_path, monkeypatch):
    """The Forgejo feed reads the dev chat, else the ops chat, through the same reader as the bot."""
    from fastapi.testclient import TestClient
    from chatops import main
    sent = []
    monkeypatch.setattr(main, "_tg_send", lambda text, chat: sent.append(chat))
    monkeypatch.setenv("HMCHATOPS_WEBHOOK_SECRET", "hook-secret-0123456789")
    raw = json.dumps({"repository": {"full_name": "labmk/HMC"}, "ref": "refs/heads/main",
                      "pusher": {"username": "mikolas"}, "commits": [{"message": "fix: a thing"}]}).encode()
    sig = hmac.new(b"hook-secret-0123456789", raw, hashlib.sha256).hexdigest()
    head = {"X-Gitea-Event": "push", "X-Gitea-Signature": sig}
    with TestClient(create_app(tmp_path, JWKS, AUD)) as c:
        plugins.put(tg_dev_chat="-77")
        assert c.post("/hook", content=raw, headers=head).status_code == 200
        plugins.put(tg_dev_chat="")
        assert c.post("/hook", content=raw, headers=head).status_code == 200
    assert sent == ["-77", "-1001"]


def test_a_value_the_bot_would_not_accept_is_refused_where_it_is_typed(client):
    for payload, key in (({"tg_user": "4 2"}, "tg_user"), ({"tg_chat": "ops"}, "tg_chat")):
        r = client.post("/api/menu/plugins/telegram/settings", headers=GOV | JSON, json=payload)
        assert r.status_code == 400 and key in r.json()["errors"] and r.json()["error"]
    r = client.post("/api/menu/plugins/addresses/settings", headers=GOV | JSON, json={"ha_api": "ftp://x"})
    assert r.status_code == 400 and "ha_api" in r.json()["errors"]
    assert settings.value("tg_user") == "42" and settings.value("ha_api") == VALUES["ha_api"]   # nothing stored


def test_a_write_needs_json(client):
    assert client.post("/api/menu/plugins/telegram/settings", headers=GOV, content=b"tg_user=1").status_code == 415
