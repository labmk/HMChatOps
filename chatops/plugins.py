"""The app's plugin values (contract 2.12, hmkit blocks/plugins.md): what the household's admin sets up in
HMC's page of this app under Plugins, kept in `plugins.json` in the data directory.

A plugin value belongs to the app, not to HMC's settings: the code that uses a value is the code that can tell
whether it is right (chatops/menu.py checks it where it is typed). Nothing here is a secret: a chat id, the
operator's id and a service address are private, never a credential, so they are stored as they are and shown
back in the forms (the tokens stay the deploy label's secrets, `scrub.SECRETS`).

Two containers read the file: the web container writes it, the `bot` sidecar reads it on every update, so a
value saved in the menu reaches the bot without a restart or a message between them. The write is a rename, so
a reader sees the old file or the new one, never half of one.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# The Telegram plugin (ops chat, operator, dev feed chat) and the addresses the bot
# queries (Prometheus, Home Assistant, the forge and the account whose repositories /backlog lists).
KEYS = ("tg_chat", "tg_user", "tg_dev_chat", "prometheus", "ha_api", "forge_api", "forge_owner")
FILE = "plugins.json"

_dir: Path | None = None


def use(data_dir: str | Path | None) -> None:
    """Where the file lives (the app's data directory); None forgets it (tests)."""
    global _dir
    _dir = Path(data_dir) if data_dir else None


def _doc() -> dict:
    """The stored document, or an empty one when there is none yet or it is not readable: a damaged file reads as
    nothing set, which is also what the gates do with a value they do not accept."""
    if _dir is None:
        return {}
    try:
        doc = json.loads((_dir / FILE).read_text())
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def get(key: str) -> str:
    v = (_doc().get("values") or {}).get(key)
    return v if isinstance(v, str) else ""


def save(values: dict[str, str]) -> None:
    """Replace the stored values. Only the web container calls this."""
    if _dir is None:
        raise RuntimeError("plugins: no data directory")
    path = _dir / FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"values": {k: v for k, v in values.items() if k in KEYS and v}}, indent=1, sort_keys=True))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def put(**values: str) -> None:
    """Change some values, keeping the rest."""
    save({**{k: get(k) for k in KEYS}, **values})
