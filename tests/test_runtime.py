"""Settings pulled from HMC: readers, startup and the bot's gates."""
import time

import pytest
from conftest import VALUES

from chatops import bot, plugins, runtime, settings, verbs
from chatops.main import create_app


def test_plugin_values_are_the_apps_and_the_address_of_hmc_is_hmcs():
    assert settings.values() == VALUES
    runtime.use({"hmc_api": "http://other:8144", "tg_user": "7"})        # HMC holds no plugin value: not read
    assert settings.value("hmc_api") == "http://other:8144" and settings.value("tg_user") == "42"
    plugins.use(None)
    assert settings.value("tg_user") == "" and set(settings.values()) == set(settings.SETTINGS)


def test_a_value_the_code_does_not_accept_reads_as_unset():
    """A sender id that is not an id must never become one: the gate compares strings, so it would
    be a gate that opens on text."""
    runtime.use({"hmc_api": 5})
    plugins.save({"tg_chat": "ops", "tg_user": "4 2", "tg_dev_chat": "-1002", "ha_api": "ftp://x",
                  "prometheus": "http://" + "x" * 301})
    assert settings.values() == {k: "" for k in settings.SETTINGS} | {"tg_dev_chat": "-1002"}


def test_only_the_address_of_hmc_is_declared():
    assert [(i["key"], i["layer"], i["default"]) for i in settings.items()] == [("hmc_api", "instance", "")]


def test_without_hmc_it_refuses_to_start(monkeypatch, tmp_path):
    monkeypatch.delenv("HMCHATOPS_HMC_URL", raising=False)
    monkeypatch.delenv("HMCHATOPS_HMC_APP_KEY", raising=False)
    runtime.reset()
    with pytest.raises(RuntimeError):
        runtime.start()
    monkeypatch.delenv("HMCHATOPS_HMC_JWKS", raising=False)
    monkeypatch.delenv("HMCHATOPS_HMC_AUD", raising=False)
    with pytest.raises(SystemExit):
        create_app(tmp_path, None, None)


def test_start_serves_without_waiting_for_hmc(monkeypatch):
    """HMC reads the document from the running app at every Update and answers app/state only
    once it declares settings: waiting for HMC first never came up (hmkit 6.16.2)."""
    monkeypatch.setenv("HMCHATOPS_HMC_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("HMCHATOPS_HMC_APP_KEY", "hma_" + "k" * 43)
    runtime.reset()
    t0 = time.monotonic()
    runtime.start()
    assert time.monotonic() - t0 < 1 and not runtime.STATE.ready.is_set() and not runtime.copied()
    assert settings.value("hmc_api") == "" and not runtime.wait_copied(0.05)


# --- the bot's gates -----------------------------------------------------------

def test_the_bot_gates_on_the_plugin_values_and_a_change_lands_without_a_restart(world):
    sent = []
    b = bot.Bot("123456789:" + "B" * 35, post=lambda m, d, timeout=30: sent.append((m, d)) or {"ok": True})
    upd = lambda chat, sender: {"update_id": 1, "message": {"chat": {"id": chat}, "from": {"id": sender}, "text": "/pods"}}
    b.update(upd(-1001, 42))
    assert "hmtree" in sent[-1][1]["text"]
    plugins.put(tg_user="7")                                     # the admin changed the operator
    n = len(sent)
    b.update(upd(-1001, 42))
    assert "not authorised" in sent[-1][1]["text"] and len(sent) == n + 1
    plugins.use(None)                                            # nothing stored: nobody is let in
    b.update(upd(-1001, 7))
    assert len(sent) == n + 1


def test_the_bot_sidecar_pulls_its_own_copy_and_starts_on_it(monkeypatch, tmp_path):
    """A pod's containers share no memory: the sidecar starts its own copy (the same app key).
    An unset token keeps it idle, never crashing."""
    monkeypatch.setenv("HMCHATOPS_DATA", str(tmp_path))
    monkeypatch.setenv("HMCHATOPS_TG_TOKEN", "123456789:" + "B" * 35)
    seen = []
    monkeypatch.setattr(runtime, "start", lambda: seen.append(("start",)))
    monkeypatch.setattr(runtime, "wait_copied", lambda s: True)
    monkeypatch.setattr(bot.Bot, "run", lambda self: seen.append(("run", self.cfg()["tg_chat"])))
    bot.main()
    assert seen == [("start",), ("run", "-1001")]
