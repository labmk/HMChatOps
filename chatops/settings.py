"""HMChatOps' values: the app's own plugin values (contract 2.12) and the one `settings` item of the document
(hmkit contract/spec.md §1, §4).

The ops chat, the operator, the dev feed chat and the Prometheus, Home Assistant and Forge addresses are
the app's own plugin values (chatops/plugins.py, drawn by chatops/menu.py). `hmc_api` is how the pod reaches
HMC and is HMC's setting.

`value()` and `values()` are the one reader: the stored value when the code accepts it, else the declared
default, so a value outside what a type can say reads as unset rather than breaking the bot or opening its gate.

The secrets are not here: they are the deploy label's `secrets`, set in HMC and given to both
containers as environment (`scrub.SECRETS`).
"""
from __future__ import annotations

import re

from . import plugins, runtime

_ID = re.compile(r"^-?\d{1,20}$")
IDS = ("tg_chat", "tg_user", "tg_dev_chat")
# The app's own, set in its menu (chatops/plugins.py): what the bot reads from and serves to.
PLUGINS = plugins.KEYS
# key: (type, default, label, help)
SETTINGS = {
    "tg_chat": ("string", "", "Ops chat id",
                "The Telegram chat commands are taken from (HMchatOps). A group's id starts with -100."),
    "tg_user": ("string", "", "Operator's Telegram user id",
                "Commands are taken from this sender only: in a group the chat id is not an identity."),
    "tg_dev_chat": ("string", "", "Dev feed chat id",
                    "Where the Forgejo feed posts (HMAlerts). Empty: the ops chat, so the feed is never lost."),
    "hmc_api": ("url", "", "HMC address",
                "HMC as this pod reaches it, e.g. http://169.254.1.2:8144 for a rootless pod on HMC's host. "
                "Empty: HMC's own origin."),
    "prometheus": ("url", "", "Prometheus", "For /probes and /alerts, e.g. http://169.254.1.2:9091."),
    "ha_api": ("url", "", "Home Assistant", "For /ha and /harestart, e.g. http://192.168.15.12:8123."),
    "forge_api": ("url", "", "Forge", "For /backlog: the Forgejo origin, e.g. https://forge.example."),
    "forge_owner": ("string", "", "Forge owner", "The account whose repositories /backlog lists."),
}


def items() -> list[dict]:
    """The `hm-settings/1` items the document declares: what HMC keeps, not the plugin values."""
    return [{"key": k, "layer": "instance", "type": t, "default": d, "label": label, "help": h, "group": "services"}
            for k, (t, d, label, h) in SETTINGS.items() if k not in PLUGINS]


def declared() -> dict[str, dict]:
    return {s["key"]: s for s in items()}


def _accepted(key: str, v) -> bool:
    """The rules the old PUT checked, now the reader's: a chat or sender id is numeric (the gate
    compares strings, so a stray value must read as unset, never as an id), an address is http(s)."""
    if not isinstance(v, str) or len(v) > 300:
        return False
    if key in IDS and v and not _ID.match(v):
        return False
    return not (SETTINGS[key][0] == "url" and v and not re.match(r"^https?://[^\s/]+(/\S*)?$", v))


def _clean(key: str, v) -> str:
    v = v.strip() if isinstance(v, str) else v
    return v if _accepted(key, v) and v else SETTINGS[key][1]


def check(key: str, v: str) -> str | None:
    """Why a value typed in the menu is refused, or None: the reader's own rules, said aloud."""
    v = v.strip()
    if not v or _accepted(key, v):
        return None
    return ("a numeric id (a group's starts with -100)" if key in IDS
            else "an http or https address, like http://host:port" if SETTINGS[key][0] == "url"
            else "at most 300 characters")


def value(key: str) -> str:
    """The effective value: the app's plugin file, or HMC's copy of its one setting."""
    return _clean(key, plugins.get(key) if key in PLUGINS else runtime.value(key))


def values() -> dict[str, str]:
    return {k: value(k) for k in SETTINGS}
