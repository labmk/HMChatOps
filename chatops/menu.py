"""HMChatOps' menu: the Plugins HMC draws in this app's own card (contract 2.12, hmkit blocks/plugins.md).

Plugins is `place: plugins` and holds two: Telegram (the ops chat the bot takes commands from, the operator
it takes them from, the chat the Forgejo feed posts to) and Addresses (the Prometheus, Home Assistant and
Forge the commands query). Each is a facts node saying what is set and a form with the values; the values are
the app's own (chatops/plugins.py), not HMC's settings. A plugin belongs to the instance, so one admin sets
each up once, here.

The tokens are not here: they are deploy secrets, set in HMC's Secrets, and a facts node only says whether
each is set. A form's `read` returns the stored ids and addresses (private, not credentials) and an empty
input stores nothing, so a field cleared in the form switches that part off, as an empty setting did.

Every node is always there (contract: ids are stable); a state change changes a node's facts, never which ids
exist. Paths are this app's routes, relative to its base; HMC prefixes the ids and rewrites the paths."""
from __future__ import annotations

import os

from . import plugins, settings

T = lambda en: {"en": en}


def _node(i: str, title: str, kind: str, **k) -> dict:
    return {"id": i, "title": T(title), "kind": kind, **k}


def _input(key: str) -> dict:
    """One form input from the declared setting, so the labels and hints are said once."""
    t, d, label, h = settings.SETTINGS[key]
    return {"key": key, "type": "string", "label": label, "help": HELP.get(key, h)}


# The form's own words: the settings' hints say where HMC read them from. `help` is a plain text, as in the kit's forms.
HELP = {
    "tg_chat": "The Telegram chat commands are taken from (HMchatOps). A group's id starts with -100. "
               "Empty: the bot answers nobody.",
    "tg_user": "Commands are taken from this sender only: in a group the chat id is not an identity. "
               "Empty: the bot answers nobody.",
    "tg_dev_chat": "Where the Forgejo feed posts (HMAlerts). Empty: the ops chat, so the feed is never lost.",
    "prometheus": "For /probes and /alerts, e.g. http://169.254.1.2:9091. Empty: those commands say it is not set up.",
    "ha_api": "For /ha and /harestart, e.g. http://192.168.15.12:8123. Empty: those commands say it is not set up.",
    "forge_api": "For /backlog: the Forgejo origin, e.g. https://forge.example. Empty: /backlog says it is not set up.",
    "forge_owner": "The account whose repositories /backlog lists.",
}

TELEGRAM = ("tg_chat", "tg_user", "tg_dev_chat")
ADDRESSES = ("prometheus", "ha_api", "forge_api", "forge_owner")


def menu() -> dict:
    """`GET <menu>`: the nodes, with HMChatOps' own ids and routes."""
    f = lambda key, label: {"key": key, "label": T(label)}
    p = "api/menu/plugins"
    return {"children": [
        _node("plugins", "Plugins", "group", place="plugins", children=[
            _node("plugins/telegram", "Telegram", "group", children=[
                _node("plugins/telegram/state", "State", "facts", read=f"{p}/telegram", fields=[
                    f("bot", "Bot"), f("ops", "Ops chat"), f("operator", "Operator"), f("dev", "Dev feed chat")]),
                _node("plugins/telegram/settings", "Chats and operator", "form", read=f"{p}/telegram/settings",
                      submit={"method": "POST", "path": f"{p}/telegram/settings"},
                      form=[_input(k) for k in TELEGRAM])]),
            _node("plugins/addresses", "Addresses", "group", children=[
                _node("plugins/addresses/state", "State", "facts", read=f"{p}/addresses", fields=[
                    f("prometheus", "Prometheus"), f("ha", "Home Assistant"), f("forge", "Forge")]),
                _node("plugins/addresses/settings", "Services", "form", read=f"{p}/addresses/settings",
                      submit={"method": "POST", "path": f"{p}/addresses/settings"},
                      form=[_input(k) for k in ADDRESSES])]),
        ])]}


def _set(v: str) -> str:
    return "set" if v else "not set"


def _token(name: str) -> str:
    return "token set" if os.environ.get(name, "").strip() else "token not set"


def telegram_state() -> dict:
    """What is set, as words, never an id: the bot idles without its token, answers nobody without both ids,
    and the feed shares the ops chat until it has a chat of its own."""
    v = settings.values()
    bot = ("idle: no bot token" if not os.environ.get("HMCHATOPS_TG_TOKEN", "").strip()
           else "polling" if v["tg_chat"] and v["tg_user"] else "polling, answers nobody until both are set")
    return {"values": {"bot": bot, "ops": _set(v["tg_chat"]), "operator": _set(v["tg_user"]),
                       "dev": "its own chat" if v["tg_dev_chat"] else "the ops chat"}}


def addresses_state() -> dict:
    v = settings.values()
    return {"values": {
        "prometheus": _set(v["prometheus"]),
        "ha": f"address {_set(v['ha_api'])}, {_token('HMCHATOPS_HA_TOKEN')}",
        "forge": f"address {_set(v['forge_api'])}, owner {_set(v['forge_owner'])}, {_token('HMCHATOPS_FORGE_TOKEN')}"}}


def form_values(keys: tuple[str, ...]) -> dict:
    """A form's initial values: what the bot reads now."""
    v = settings.values()
    return {"values": {k: v[k] for k in keys}}


def save(keys: tuple[str, ...], body: dict) -> dict[str, str]:
    """Check the typed values and keep them. Returns the refusals, `{key: why}`, and stores nothing when there
    are any."""
    typed = {k: str(body.get(k) or "").strip() for k in keys}
    bad = {k: f"{settings.SETTINGS[k][2]} must be {why}" for k, v in typed.items()
           if (why := settings.check(k, v))}
    if bad:
        return bad
    plugins.put(**typed)
    return {}
