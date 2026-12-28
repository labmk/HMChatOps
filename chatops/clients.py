"""The pod's reach: HTTP to HMC's ops API (agent sessions included), Prometheus, Home Assistant
and the forge. Nothing here runs a command or touches a file outside /data.

Each call returns parsed JSON or raises `Unavailable` with a sentence a verb can print. A
credential never appears in that sentence: `scrub` runs over every reply anyway, and the token
stays in a header, never in a URL.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 30


class Unavailable(ValueError):
    """The service did not answer, or answered with an error. The text is printed as it is."""


def _secret(name: str) -> str:
    return os.environ.get(f"HMCHATOPS_{name}", "").strip()


def http(method: str, url: str, body=None, headers: dict | None = None, timeout: int = TIMEOUT,
         what: str = "") -> tuple[int, object]:
    """(status, parsed body). An HTTP error status is returned, not raised: callers name the
    cases they expect (202, 409). A connection failure raises Unavailable."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/json", **({"Content-Type": "application/json"} if data else {}),
        **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except (OSError, ValueError) as e:
        raise Unavailable(f"{what or urllib.parse.urlsplit(url).netloc} unreachable: "
                          f"{type(e).__name__}") from None
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {"error": raw[:200].decode("utf-8", "replace")}


def _error(d) -> str:
    return (d.get("error") or d.get("message") or "") if isinstance(d, dict) else ""


class HMC:
    """HMC's ops API under the token `hmchatops` (`HMCHATOPS_HMC_TOKEN`)."""

    def __init__(self, base: str):
        self.base = base.rstrip("/") + "/_hmc/api/ops"

    def call(self, method: str, path: str, body=None, timeout: int = TIMEOUT) -> tuple[int, object]:
        tok = _secret("HMC_TOKEN")
        if not tok:
            raise Unavailable("HMC token not set: give HMCHATOPS_HMC_TOKEN in HMC's app secrets")
        return http(method, self.base + path, body, {"Authorization": f"Bearer {tok}"}, timeout, "HMC")

    def get(self, path: str, timeout: int = TIMEOUT):
        st, d = self.call("GET", path, timeout=timeout)
        if st != 200:
            raise Unavailable(f"HMC {path}: HTTP {st} {_error(d)}".rstrip())
        return d


class Prometheus:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def get(self, path: str):
        st, d = http("GET", self.base + path, timeout=20, what="Prometheus")
        if st != 200 or not isinstance(d, dict) or d.get("status") != "success":
            raise Unavailable(f"Prometheus {path.split('?')[0]}: HTTP {st} {_error(d)}".rstrip())
        return d["data"]


class HA:
    """Home Assistant's REST API under a long-lived token (`HMCHATOPS_HA_TOKEN`)."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body=None, timeout: int = TIMEOUT):
        tok = _secret("HA_TOKEN")
        if not tok:
            raise Unavailable("Home Assistant token not set: give HMCHATOPS_HA_TOKEN in HMC")
        st, d = http(method, self.base + path, body, {"Authorization": f"Bearer {tok}"}, timeout,
                     "Home Assistant")
        if st >= 300:
            raise Unavailable(f"Home Assistant {path}: HTTP {st} {_error(d)}".rstrip())
        return d


class Forge:
    """Forgejo's API under a token that may read and write issues (`HMCHATOPS_FORGE_TOKEN`)."""

    def __init__(self, base: str, owner: str):
        self.base, self.owner = base.rstrip("/") + "/api/v1", owner

    def call(self, method: str, path: str, body=None):
        tok = _secret("FORGE_TOKEN")
        if not tok:
            raise Unavailable("forge token not set: give HMCHATOPS_FORGE_TOKEN in HMC")
        st, d = http(method, self.base + path, body, {"Authorization": f"token {tok}"}, what="the forge")
        if st >= 300:
            raise Unavailable(f"forge {path.split('?')[0]}: HTTP {st} {_error(d)}".rstrip())
        return d
