"""What leaves the house is scrubbed: replies go to Telegram, a third-party cloud.

Two layers:

- `scrub(text)`: exact values of this app's own secrets (read on every call, so a rotated one is
  caught at once), then shapes and keywords for secrets we do not own (an upstream service echoing
  its credentials, a JWT in a traceback). Best effort: it reduces routine leakage, it does not
  make a log safe to publish, which is why `/logs` is capped as well.
- `guard_stderr()`: the Bot API URL carries the token (`api.telegram.org/bot<TOKEN>/...`) and an
  exception message carries the URL. Every stderr write passes through the token pattern.
"""
from __future__ import annotations

import os
import re
import sys

SECRETS = ("HMCHATOPS_TG_TOKEN", "HMCHATOPS_WEBHOOK_SECRET", "HMCHATOPS_HMC_TOKEN",
           "HMCHATOPS_HA_TOKEN", "HMCHATOPS_FORGE_TOKEN")
# Not in the deploy label: HMC mints it and puts it in the pod (spec.md §4 App state).
MINTED = ("HMCHATOPS_HMC_APP_KEY",)
MIN_LEN = 8        # below this an exact-value match is noise

TG_TOKEN = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")
# The keyword must allow a prefix: `\bpassword` never matches inside DB_PASSWORD, because `_` is a
# word character, and prefixed names are the common shape in container logs.
_KV = re.compile(
    r'(?i)([\w.\-]*(?:token|secret|password|passwd|api[_-]?key|access[_-]?key|authorization))'
    r'(["\']?\s*[=:]\s*["\']?)([^\s"\',;)]{6,})')
_BEARER = re.compile(r'(?i)\b(bearer|basic)\s+([A-Za-z0-9._\-+/=]{12,})')
_JWT = re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}')
_HMC = re.compile(r'\bhm[cta]_[A-Za-z0-9_-]{20,}')
_URL_CRED = re.compile(r'//[^@/\s]*@')


def _values() -> list[str]:
    vals = [os.environ.get(k, "") for k in SECRETS + MINTED]
    return sorted({v for v in vals if len(v) >= MIN_LEN}, key=len, reverse=True)


def scrub(text: str) -> str:
    for v in _values():
        text = text.replace(v, "<secret>")
    text = TG_TOKEN.sub("<token>", text)
    text = _JWT.sub("<jwt>", text)
    text = _HMC.sub("<token>", text)
    text = _BEARER.sub(lambda m: f"{m.group(1)} <secret>", text)
    text = _URL_CRED.sub("//<cred>@", text)
    return _KV.sub(lambda m: f"{m.group(1)}{m.group(2)}<secret>", text)


class _Scrubbed:
    def __init__(self, stream):
        self._s = stream

    def write(self, text):
        return self._s.write(TG_TOKEN.sub("<token>", str(text)))

    def __getattr__(self, name):
        return getattr(self._s, name)


def guard_stderr() -> None:
    if not isinstance(sys.stderr, _Scrubbed):
        sys.stderr = _Scrubbed(sys.stderr)


def log(line: str) -> None:
    sys.stderr.write(line.rstrip("\n") + "\n")
    sys.stderr.flush()
