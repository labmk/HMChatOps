"""The dev feed: Forgejo webhooks into the dev chat, one line per event.

It only ever sends: no command, no HMC call. Authenticated by the webhook secret
(`HMCHATOPS_WEBHOOK_SECRET`): an HMAC-SHA256 of the body (`X-Gitea-Signature`, or the Forgejo and
GitHub spellings), or the secret itself in `Authorization` for a Forgejo that sends that instead.

- **Silent delivery**: the feed is a log read when wanted, not an alert. A branch, PR, merge,
  delete cycle is several lines, and buzzing a phone for each trains you to mute the chat that
  also carries the alerts.
- **The filter lives here**: Forgejo expands `issues` and `pull_request` into their label, assign,
  sync and review sub-events and cannot be told otherwise; they arrive under the parent event and
  differ only by `action`.
- **Always 200 for a filtered event**: a non-2xx marks the delivery red in Forgejo's history,
  which makes "ignored on purpose" look like "broken".
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os

from . import scrub

NOISY_ACTIONS = {"synchronized", "label_updated", "assigned", "unassigned", "milestoned",
                 "demilestoned", "reviewed", "review_requested", "review_request_removed", "edited"}


def secret() -> bytes:
    return os.environ.get("HMCHATOPS_WEBHOOK_SECRET", "").strip().encode()


def verified(raw: bytes, headers) -> bool:
    key = secret()
    if not key:
        return False
    good = hmac.new(key, raw, hashlib.sha256).hexdigest()
    sig = (headers.get("x-gitea-signature") or headers.get("x-forgejo-signature")
           or (headers.get("x-hub-signature-256") or "").replace("sha256=", ""))
    authz = headers.get("authorization") or ""
    return bool((sig and hmac.compare_digest(sig, good))
                or (authz and hmac.compare_digest(authz.encode(), key))
                or (authz and hmac.compare_digest(authz.encode(), b"Bearer " + key)))


def line(event: str, p: dict) -> str | None:
    """One line per event, or None for one that is not posted."""
    repo = (p.get("repository") or {}).get("full_name", "?")
    if p.get("action") in NOISY_ACTIONS:
        return None
    if event == "push":
        commits = p.get("commits") or []
        who = (p.get("pusher") or {}).get("username", "?")
        ref = (p.get("ref") or "").replace("refs/heads/", "")
        head = commits[0].get("message", "").splitlines()[0] if commits and commits[0].get("message") else ""
        return f"⬆ {repo}@{ref}: {who} pushed {len(commits)} commit(s): {head}"
    if event == "pull_request":
        pr = p.get("pull_request") or {}
        act = p.get("action", "?")
        if act == "closed" and pr.get("merged"):
            act = "merged"
        return f"⇄ {repo} PR #{pr.get('number')} {act}: {pr.get('title', '')}"
    if event == "issues":
        iss = p.get("issue") or {}
        return f"● {repo} issue #{iss.get('number')} {p.get('action', '?')}: {iss.get('title', '')}"
    if event == "issue_comment":
        iss = p.get("issue") or {}
        return f"💬 {repo} #{iss.get('number')} comment by {(p.get('sender') or {}).get('username', '?')}"
    if event == "release":
        rel = p.get("release") or {}
        return f"🏷 {repo} release {rel.get('tag_name', '')} {p.get('action', '')}".rstrip()
    if event in ("create", "delete"):
        return f"⎇ {repo} {event} {p.get('ref_type', '')} {p.get('ref', '')}"
    return f"· {repo} {event}"


def receive(raw: bytes, headers, send) -> tuple[int, str]:
    """(status, body) for one delivery; `send(text)` posts a line."""
    if not verified(raw, headers):
        # Never silent: a rejected hook is otherwise invisible. Header names only, never values.
        scrub.log(f"webhook REJECTED event={headers.get('x-gitea-event', '?')} "
                  f"secret_set={bool(secret())} headers={sorted(headers.keys())}")
        return 403, "bad signature"
    try:
        payload = json.loads(raw.decode() or "{}")
    except ValueError:
        return 400, "not JSON"
    text = line(headers.get("x-gitea-event") or headers.get("x-forgejo-event") or "?",
                payload if isinstance(payload, dict) else {})
    if text:
        send(text)
    return 200, "ok"
