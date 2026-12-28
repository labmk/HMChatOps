"""Instance settings, pulled from HMC (hmkit contract/spec.md §4 App state).

HMC is the one store: the document declares
`settings` (chatops/settings.py), HMC's Settings page edits them, and this module holds the copy
`chatops/hmstate.py` keeps current by a long poll. Nothing here writes a value and nothing reaches
the database: a value lives in memory only.

Every process holds its own copy: the web container and the `bot` sidecar each call `start()` (a
pod's containers share no memory), so a value HMC changes reaches both without one telling the other.

The app serves before the first copy arrives: HMC reads the document from the running app, so waiting
for HMC first would deadlock.
"""
from __future__ import annotations

import os
from typing import Any

from . import hmstate

STATE = None


class _Pulled(hmstate.AppState):
    def refresh(self, wait=0):
        first = self.version is None
        changed = super().refresh(wait)
        if changed and first:
            print(f"[settings] first copy from HMC, {len(self.settings)} key(s)", flush=True)
        return changed


class Fixed:
    """A copy that never changes: the tests' stand-in for HMC (`use`)."""
    def __init__(self, values: dict):
        self.settings, self.people, self.version = dict(values), [], "fixed"

    def stop(self):
        pass


def use(values: dict | None = None) -> None:
    """Tests only: hold `values` as HMC's copy."""
    global STATE
    STATE = Fixed(values or {})


def reset() -> None:
    """Tests only: forget the copy and any poll thread."""
    global STATE
    if STATE is not None:
        STATE.stop()
    STATE = None


def start() -> None:
    """The first copy and then the long poll, on a thread (hmstate.AppState.start): returns at
    once, every value at its default until the copy.
    Without HMCHATOPS_HMC_URL and HMCHATOPS_HMC_APP_KEY HMChatOps refuses to start: it runs only
    under HMC."""
    global STATE
    if STATE is not None:
        return
    STATE = _Pulled(os.environ.get("HMCHATOPS_HMC_URL"), os.environ.get("HMCHATOPS_HMC_APP_KEY"), "hmchatops")
    STATE.start()


def stop() -> None:
    if STATE is not None:
        STATE.stop()


def copied() -> bool:
    """True once the first copy from HMC is held."""
    return STATE is not None and STATE.version is not None


def wait_copied(seconds: float) -> bool:
    """Block up to `seconds` for the first copy (the bot's start); True when it is held."""
    return STATE is not None and (STATE.version is not None or STATE.ready.wait(seconds))


def value(key: str) -> Any:
    """HMC's value for `key`; None where HMC holds none."""
    v = STATE.settings.get(key) if STATE is not None else None
    return v if v not in (None, "") else None

