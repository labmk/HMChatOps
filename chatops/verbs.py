"""The allowlist: every command HMChatOps runs, by name, with checked arguments.

docs/architecture.md, "Commands", holds the rules; each in one line here:

- No shell and no free text into a command: a verb is a name in VERBS, an app name is checked
  against HMC's own list, a Home Assistant entity or domain against a pattern.
- Tiers mirror the `ask` list agents run under: tier 0 reads, tier 1 is reversible and runs at
  once, tier 2 answers with a one-time token and runs only on `/confirm <token>` within
  CONFIRM_TTL, from the same channel and sender that raised it (a token raised by one person
  cannot be redeemed by another in the same group).
- Arguments are checked BEFORE a token is issued, so a confirm never ends in a usage line.
- Undoing a tier-2 action is never tier 2: `/reboot cancel` must fit inside the reboot's window,
  and a confirm round trip typed on a phone can outlast it.
- What a listing prints is what the command takes: an id stop refuses leaves sessions running.
- `/help` is generated from VERBS, so the menu cannot drift from what runs.
"""
from __future__ import annotations

import os
import re
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit

from . import clients, scrub
from .clients import Unavailable

CONFIRM_TTL = 60
LOG_TAIL_DEFAULT = 40
LOG_TAIL_MAX = 200
OP_WAIT = 240             # seconds an HMC op is followed before handing back
OP_POLL = 3
HA_DOMAINS = ["automation", "script", "scene", "template", "input_boolean", "group", "rest",
              "command_line"]
_ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
_DOMAIN = re.compile(r"^[a-z_]{1,40}$")
_REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_APP = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_TAG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")


@dataclass
class Ctx:
    """One command's view of the world: the settings as HMC set them, and the clients."""
    hmc: clients.HMC
    prom: clients.Prometheus | None
    ha: clients.HA | None
    forge: clients.Forge | None
    sleep: object = time.sleep
    wait: int = OP_WAIT
    pending: dict = field(default_factory=dict)


def context(values: dict, pending: dict) -> Ctx:
    aud = os.environ.get("HMCHATOPS_HMC_AUD", "")
    origin = f"{urlsplit(aud).scheme}://{urlsplit(aud).netloc}" if aud else ""
    return Ctx(hmc=clients.HMC(values.get("hmc_api") or origin),
               prom=clients.Prometheus(values["prometheus"]) if values.get("prometheus") else None,
               ha=clients.HA(values["ha_api"]) if values.get("ha_api") else None,
               forge=(clients.Forge(values["forge_api"], values.get("forge_owner") or "")
                      if values.get("forge_api") else None), pending=pending)


def _need(svc, what: str):
    if svc is None:
        raise ValueError(f"{what} is not set up: set its address in HMC's page of HMChatOps, Plugins, Addresses")
    return svc


# ------------------------------------------------------------------ HMC apps

def apps(ctx: Ctx) -> dict[str, dict]:
    return {r["app"]: r for r in ctx.hmc.get("/apps").get("apps", [])}


def app_names(ctx: Ctx) -> list[str]:
    """For the pickers: every app HMC lists. A hand app is listed so /logs can pick it."""
    try:
        return sorted(apps(ctx))
    except Unavailable:
        return []


def need_app(ctx: Ctx, args: list[str], owned: bool = True) -> tuple[str, dict]:
    name = args[0] if args else ""
    rows = apps(ctx)
    row = rows.get(name) if _APP.match(name) else None
    if not row:
        raise ValueError(f"app required, one of: {', '.join(sorted(rows)) or '(none)'}")
    if owned and row.get("owner") != "hmc":
        # A hand unit (traefik, ci, HMC itself) is not HMC's to act on; this pod has no systemd.
        raise ValueError(f"{name} is a hand unit HMC does not own: act on it on the host")
    return name, row


def _follow(ctx: Ctx, app: str, kind: str, body=None) -> str:
    """POST an op, then follow it until it leaves `running` or ctx.wait runs out."""
    st, d = ctx.hmc.call("POST", f"/apps/{app}/{kind}", body)
    if st != 202:
        return f"{app}: HMC refused {kind}: HTTP {st} {clients._error(d)}".rstrip()
    op, deadline, cur = d.get("op"), time.time() + ctx.wait, {}
    while time.time() < deadline:
        ctx.sleep(OP_POLL)
        st, cur = ctx.hmc.call("GET", f"/apps/{app}/operations/{op}")
        if st == 200 and cur.get("state") != "running":
            break
    state = cur.get("state", "?")
    if state == "running":
        return (f"{app}: HMC op {op} ({kind}) still running after {ctx.wait}s; "
                f"/updates or HMC's Operations fold shows the result")
    # An uninstall moves no image: its op has none, and "? -> ?" read like a failure.
    imgs = (f"  {cur.get('from_image') or '?'} -> {cur.get('to_image') or '?'}\n"
            if cur.get("from_image") != cur.get("to_image") else "")
    return f"{app}: HMC op {op} {kind} -> {state}\n{imgs}  {cur.get('detail') or ''}".rstrip()


# ------------------------------------------------------------------ tier 0

def v_status(ctx, a, u):
    v = ctx.hmc.get("/host").get("values", {})
    return (f"up {v.get('up')}\nload {v.get('loadavg')}\nmemory {v.get('mem')}\n"
            f"disk {v.get('root')}\nscheduled: {v.get('scheduled')}")


def v_disk(ctx, a, u):
    root = ctx.hmc.get("/host").get("values", {}).get("root")
    s = ctx.hmc.get("/space").get("values", {})
    return (f"root: {root}\nfilesystems: {s.get('filesystems')}\nimages: {s.get('images')}\n"
            f"largest apps: {s.get('apps')}\njournal: {s.get('journal')}\n"
            f"measured {s.get('measured')}; last cleanup {s.get('last_cleanup')}")


def v_pods(ctx, a, u):
    """Restart counts are summed across an app's containers: a climbing count is how a
    false-positive healthcheck crash loop shows, since such a container reads running."""
    lines = ["app              owner  state    up    restarts"]
    for name, r in sorted(apps(ctx).items()):
        c = r.get("containers") or {}
        up, total, rs = c.get("running", 0), c.get("total", 0), c.get("restarts", 0)
        flag = ("  <-- restarting?" if rs > 2 else
                "  <-- NO CONTAINERS" if r.get("state") == "running" and not total else
                "  <-- not all up" if up < total else "")
        lines.append(f"{name:<16} {r.get('owner', '?'):<6} {r.get('state', '?'):<8} "
                     f"{up}/{total:<3} {rs}{flag}")
    return "\n".join(lines)


def v_logs(ctx, a, u):
    """Capped here and scrubbed twice: the agent blanks the app's own secrets, this side the
    pod's and every secret-shaped string, because the reply leaves the house."""
    name, _ = need_app(ctx, a, owned=False)
    asked = int(a[1]) if len(a) > 1 and a[1].isdigit() else LOG_TAIL_DEFAULT
    n = max(1, min(asked, LOG_TAIL_MAX))
    lines = ctx.hmc.get(f"/apps/{name}/logs?lines={n}").get("lines", [])
    capped = f" (asked {asked}, capped at {LOG_TAIL_MAX})" if asked > n else ""
    return f"{name}: last {n} lines{capped}, secrets scrubbed\n\n" + scrub.scrub("\n".join(lines))


def v_probes(ctx, a, u):
    rs = _need(ctx.prom, "Prometheus").get("/api/v1/query?query=probe_success")["result"]
    bad = [r for r in rs if r["value"][1] != "1"]
    head = f"{len(rs) - len(bad)}/{len(rs)} probes up"
    if bad:
        return head + "\nDOWN: " + ", ".join(r["metric"].get("instance", "?") for r in bad)
    return head + ", all green"


def v_alerts(ctx, a, u):
    al = [x for x in _need(ctx.prom, "Prometheus").get("/api/v1/alerts")["alerts"]
          if x.get("state") == "firing"]
    if not al:
        return "no alerts firing"
    return "\n".join(f"FIRING {x['labels'].get('alertname')} {x['labels'].get('instance', '')}".rstrip()
                     for x in al)


def v_updates(ctx, a, u):
    """OS packages through HMC's agent, then HMC's updates module: one decision per app from its
    registry's tags. Nothing updates on its own."""
    try:
        os_ = ctx.hmc.get("/host/updates", timeout=210)
        n = os_.get("count")
        lines = [f"OS updates pending: {n} ({os_.get('manager')})" if n is not None
                 else "OS updates: no package manager answered"]
    except Unavailable as e:
        lines = [f"OS updates: {e}"]
    ready = []
    try:
        d = ctx.hmc.get("/updates")
        age = int((time.time() - d["looked"]) / 60) if d.get("looked") else None
        lines.append("\nHMC apps, one decision each" + (f" (looked {age}m ago):" if age is not None
                                                         else " (not looked yet):"))
        for dec in ("update", "hold", "floating", "current"):
            rows = [r for r in d.get("apps") or [] if r.get("decision") == dec]
            if not rows:
                continue
            lines.append(f"{dec} ({len(rows)})")
            for r in rows:
                stale = " (stale)" if r.get("stale") else ""
                if dec == "current":
                    lines.append(f"  {r['app']} {r.get('running')}{stale}")
                    continue
                lines.append(f"  {r['app']} {r.get('running')} -> {r.get('newest') or '?'}{stale}"
                             f"\n      {r.get('reason', '')}")
                if dec == "update":
                    ready.append(f"  /updatepods {r['app']} {r['newest']}")
    except Unavailable as e:
        lines.append(f"\nHMC updates: {e}")
    if ready:
        lines.append("\nready (still confirmed, nothing updates on its own):")
        lines += ready
    return "\n".join(lines)


def _ha_check(ha) -> tuple[bool, str]:
    d = ha.call("POST", "/api/config/core/check_config", {}, timeout=120)
    ok = d.get("result") == "valid"
    return ok, "config valid" if ok else f"config {d.get('result')}:\n{d.get('errors') or ''}".rstrip()


def v_ha(ctx, a, u):
    """check, state and reload. Device control is deliberately absent: conversational control
    of the house lives in Home Assistant itself, in its own chat."""
    ha = _need(ctx.ha, "Home Assistant")
    sub = a[0] if a else "check"
    if sub == "check":
        return _ha_check(ha)[1]
    if sub == "state" and len(a) > 1 and _ENTITY.match(a[1]):
        d = ha.call("GET", f"/api/states/{a[1]}")
        attrs = "\n".join(f"  {k}: {v}" for k, v in list((d.get("attributes") or {}).items())[:20])
        return f"{d.get('entity_id')}: {d.get('state')}\nchanged {d.get('last_changed')}\n{attrs}".rstrip()
    if sub == "reload" and len(a) > 1 and _DOMAIN.match(a[1]):
        ok, why = _ha_check(ha)
        if not ok:
            return "refusing reload, the check failed:\n" + why
        ha.call("POST", f"/api/services/{a[1]}/reload", {}, timeout=120)
        return f"reloaded: {a[1]}"
    return "usage: /ha check | /ha state <entity_id> | /ha reload <domain>"


BACKLOG_USAGE = ('usage: /backlog list [repo ...] | add <repo> "<title>" --verify CMD [--body TEXT] '
                 '| reject <repo> "<title>" --reason WHY | close <repo>#<n> [reason]')


def _flags(argv: list[str], allowed: tuple) -> tuple[str, dict]:
    if not argv:
        raise ValueError(BACKLOG_USAGE)
    title, got, rest = argv[0], {}, argv[1:]
    while rest:
        flag, rest = rest[0], rest[1:]
        if flag not in allowed or not rest:
            raise ValueError(f"unknown flag: {flag}\n{BACKLOG_USAGE}")
        got[flag], rest = rest[0], rest[1:]
    return title, got


def _repo(forge, name: str) -> str:
    if not _REPO.match(name or ""):
        raise ValueError(BACKLOG_USAGE)
    return f"{quote(forge.owner)}/{quote(name)}"


def _issue(forge, repo: str, title: str, body: str, label: str) -> dict:
    r = _repo(forge, repo)
    lid = next((x["id"] for x in forge.call("GET", f"/repos/{r}/labels") if x.get("name") == label), None)
    return forge.call("POST", f"/repos/{r}/issues",
                      {"title": title, "body": body.strip(), "labels": [lid] if lid else []})


def v_backlog(ctx, a, u):
    """The forge's open issues are the backlog (hmcode rules/common.md §5); there is no file."""
    forge = _need(ctx.forge, "The forge")
    if not a or a[0] == "list":
        want, out, page = set(a[1:]), {}, 1
        while page <= 20:
            batch = forge.call("GET", f"/repos/issues/search?state=open&type=issues"
                                      f"&owner={quote(forge.owner)}&limit=50&page={page}")
            for i in batch:
                r = i["repository"]["name"]
                if not want or r in want:
                    out.setdefault(r, []).append((i["number"], i["title"]))
            if len(batch) < 50:
                break
            page += 1
        if not out:
            return "backlog is empty: nothing blocked or deferred"
        lines = []
        for r in sorted(out, key=str.lower):
            lines.append(f"{r}: {len(out[r])} open")
            lines += [f"  #{n:<4} {t}" for n, t in sorted(out[r])]
        return "\n".join(lines)
    if a[0] == "add":
        title, f = _flags(a[2:], ("--body", "--verify"))
        if not f.get("--verify"):
            raise ValueError("an open item needs --verify: the one command that CLOSES it")
        body = f.get("--body", "") + ("\n\n**verify:** *the command that closes this item; run it, "
                                      f"and if it passes, close.*\n```sh\n{f['--verify']}\n```")
        i = _issue(forge, a[1] if len(a) > 1 else "", title, body, "todo")
        return f"opened {a[1]}#{i['number']}  {i['title']}\n{i.get('html_url', '')}"
    if a[0] == "reject":
        title, f = _flags(a[2:], ("--body", "--reason"))
        if not f.get("--reason"):
            raise ValueError("a rejection needs --reason (conceptual mismatch, or why it is infeasible)")
        i = _issue(forge, a[1] if len(a) > 1 else "", title,
                   f.get("--body", "") + f"\n\n**REJECTED:** {f['--reason']}", "rejected")
        forge.call("PATCH", f"/repos/{_repo(forge, a[1])}/issues/{i['number']}", {"state": "closed"})
        return f"rejected {a[1]}#{i['number']}  {i['title']}\n{i.get('html_url', '')}"
    if a[0] == "close":
        rest = a[1].split("#", 1) + a[2:] if len(a) > 1 and "#" in a[1] else a[1:]
        if len(rest) < 2 or not rest[1].isdigit():
            raise ValueError(BACKLOG_USAGE)
        r, n, reason = _repo(forge, rest[0]), rest[1], " ".join(rest[2:])
        if reason:
            forge.call("POST", f"/repos/{r}/issues/{n}/comments", {"body": reason})
        forge.call("PATCH", f"/repos/{r}/issues/{n}", {"state": "closed"})
        return f"closed {rest[0]}#{n}"
    return BACKLOG_USAGE


def v_hm(ctx, a, u):
    return ("/diff and /deploy are hm's sync.sh: run it on the host. This pod has no host "
            "checkout.")


# ------------------------------------------------------------------ tier 1

def v_restart(ctx, a, u):
    name, _ = need_app(ctx, a)
    return _follow(ctx, name, "restart")


# Agent sessions through HMC (scope `agents`): HMC's agent relays to
# the host's backend, so this pod mounts no socket and works on a host without one. The rows are
# data; the table and the picker are drawn here, never parsed back out of text.
AGENT_START_WAIT = 150     # a Codex start takes up to 90 s on the backend
_SESSION = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def agent_usage(provider: str) -> str:
    return f"usage: /{provider} session [name] | list | stop <name> | stop all"


def agent_sessions(ctx) -> dict:
    return ctx.hmc.get("/agents")


def agent_names(ctx, provider: str) -> list[str]:
    """Live session names for the stop picker; [] when HMC or the backend cannot list."""
    try:
        d = agent_sessions(ctx)
    except Unavailable:
        return []
    return [r["name"] for r in d.get("sessions") or [] if r.get("provider") == provider]


def agent_providers(ctx) -> list[str] | None:
    """The providers this host offers that have a verb here; None when HMC did not answer."""
    try:
        d = agent_sessions(ctx)
    except Unavailable:
        return None
    return [p["id"] for p in d.get("providers") or [] if p.get("id") in ("claude", "codex")]


def _age(s) -> str:
    if not isinstance(s, int):
        return "?"
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    return f"{d}d{h}h" if d else f"{h}h{m}m" if h else f"{m}m"


def session_table(d: dict, provider: str) -> str:
    """ccgram's dashboard as text: one row per session, working or idle beside its age."""
    if not d.get("available"):
        return "no agent sessions on this host: HMC has no sessions backend there"
    prov = next((p for p in d.get("providers") or [] if p.get("id") == provider), None)
    if not prov:
        return f"{provider} is not installed on this host"
    label = prov.get("label") or provider
    if (d.get("errors") or {}).get(provider):
        return f"{label}: listing failed: {d['errors'][provider]}"
    rows = [r for r in d.get("sessions") or [] if r.get("provider") == provider]
    if not rows:
        return f"no {label} sessions running"
    lines = [f"{'name':<18} {'age':<7} {'now':<8} shown as"]
    for r in rows:
        now = r.get("activity") or r.get("state") or "?"
        if r.get("state") == "exited":
            now = "exited"
        lines.append(f"{r.get('name', '?'):<18} {_age(r.get('age_s')):<7} {now:<8} {r.get('remote_name') or ''}")
    lines.append(f"\n{len(rows)} session(s), take over in: {prov.get('attach') or label}"
                 f"\n/{provider} stop <name>, or /{provider} stop all")
    return "\n".join(lines)


def _resolve_session(d: dict, provider: str, tok: str) -> str | None:
    """Any spelling a listing shows (the name, Remote Control's name, a tmux id, screen's
    `<pid>.hmrc-<name>`) -> the name HMC takes."""
    rows = [r for r in d.get("sessions") or [] if r.get("provider") == provider]
    for r in rows:
        if tok in (r.get("name"), r.get("remote_name")):
            return r["name"]
    tail = tok.split(".", 1)[-1]
    hits = [r["name"] for r in rows if r.get("name") and tail.endswith("-" + r["name"])]
    return hits[0] if len(hits) == 1 else None


def _agents(ctx, provider: str, a: list[str]) -> str:
    if not a or a[0] not in ("session", "list", "stop") or len(a) > 2:
        return agent_usage(provider)
    if a[0] == "list":
        return scrub.scrub(session_table(agent_sessions(ctx), provider))
    if a[0] == "session":
        body = {"name": a[1]} if len(a) > 1 else {}
    else:
        d = agent_sessions(ctx)
        if len(a) < 2:
            return f"usage: /{provider} stop <name> | all\n\n" + session_table(d, provider)
        name = "all" if a[1] == "all" else _resolve_session(d, provider, a[1])
        if name is None:
            return f"no session matching '{a[1]}'\n\n" + session_table(d, provider)
        body = {"name": name}
    op = "start" if a[0] == "session" else "stop"
    if body.get("name") and not _SESSION.match(body["name"]):
        return "name: 1-32 letters, digits, underscores or hyphens"
    st, d = ctx.hmc.call("POST", f"/agents/{provider}/{op}", body, timeout=AGENT_START_WAIT)
    if st != 200:
        return scrub.scrub(f"{provider} {op}: {clients._error(d) or f'HTTP {st}'}")
    return scrub.scrub(d.get("text") or f"{op}: done")


def v_claude(ctx, a, u):
    """Persistent Remote Control sessions on claude.ai/code, through HMC."""
    return _agents(ctx, "claude", a)


def v_codex(ctx, a, u):
    """Named Codex tmux sessions, through HMC."""
    return _agents(ctx, "codex", a)


# ------------------------------------------------------------------ tier 2

def c_stop(ctx, a):
    need_app(ctx, a)


def v_stop(ctx, a, u):
    name, _ = need_app(ctx, a)
    return _follow(ctx, name, "stop")


UNINSTALL_USAGE = "usage: /uninstall <hmc-app> [keep|aside]  (data kept by default)"


def c_uninstall(ctx, a):
    """HMC stops the app and forgets it; the data is never deleted. `keep` (the default, so a
    bare name cannot move anything) leaves it, `aside` moves it under /data/.wiped/."""
    if not a or a[0] in ("keep", "aside"):
        raise ValueError(UNINSTALL_USAGE)
    if len(a) > 1 and a[1] not in ("keep", "aside"):
        raise ValueError("data must be keep or aside; nothing is ever deleted")
    need_app(ctx, a)


def v_uninstall(ctx, a, u):
    name, _ = need_app(ctx, a)
    return _follow(ctx, name, "uninstall", {"confirm": name, "data": a[1] if len(a) > 1 else "keep"})


def c_updatepods(ctx, a):
    """The tag is required, so the confirm prompt shows exactly what will run."""
    name, row = need_app(ctx, a)
    if len(a) < 2 or not _TAG.match(a[1]):
        avail = row.get("tags_available") or []
        raise ValueError(f"/updatepods {name} <tag>\nrunning {row.get('tag') or '?'}; "
                         f"available: {', '.join(avail[:10]) or 'none'}")


def v_updatepods(ctx, a, u):
    """HMC swaps the tag, waits for running and rolls back on its own."""
    name, _ = need_app(ctx, a)
    return _follow(ctx, name, "update", {"tag": a[1]})


def c_harestart(ctx, a):
    _need(ctx.ha, "Home Assistant")


def v_harestart(ctx, a, u):
    _need(ctx.ha, "Home Assistant").call("POST", "/api/services/homeassistant/restart", {}, timeout=60)
    return "Home Assistant is restarting; /ha check once it answers again"


def c_reboot(ctx, a):
    if a:
        raise ValueError("usage: /reboot | /reboot cancel")
    pending = (ctx.hmc.get("/host").get("pending") or {})
    if pending:
        left = max(0, int(pending.get("at", 0) - time.time()))
        raise ValueError(f"a {pending.get('action')} is already {left}s away; /reboot cancel stops it")


def v_reboot(ctx, a, u):
    """Scheduled by HMC's agent, never immediate: the answer has to reach the chat before the
    host goes down, or a reboot cannot be told from a crashed bot; and the cancel needs a window."""
    if a and a[0] == "cancel":
        st, d = ctx.hmc.call("POST", "/host/cancel")
        if st != 200:
            return f"could NOT cancel: HTTP {st} {clients._error(d)}. SSH in now."
        return (f"{d['cancelled']} cancelled: the host stays up" if d.get("cancelled")
                else "nothing is scheduled")
    st, d = ctx.hmc.call("POST", "/host/reboot")
    if st != 200:
        return f"could not schedule the reboot: HTTP {st} {clients._error(d)}".rstrip()
    try:
        live = session_table(agent_sessions(ctx), "claude")
    except Unavailable as e:
        live = str(e)
    return (f"REBOOTING in {d.get('delay')}s.\n"
            "Reply /reboot cancel to stop it, no confirmation needed.\n\n"
            "Everything on the host goes with it, this bot too; it comes back on its own once "
            "the host is up.\n"
            f"Remote Control sessions that will be lost:\n{live}")


# name -> (handler, tier, help, check before a confirm token)
VERBS = {
    "status": (v_status, 0, "host uptime, load, memory, disk", None),
    "pods": (v_pods, 0, "apps, containers up, restart counts", None),
    "logs": (v_logs, 0, f"<app> [n]: tail logs (default {LOG_TAIL_DEFAULT}, max {LOG_TAIL_MAX}, scrubbed)", None),
    "disk": (v_disk, 0, "filesystems, image stores, largest apps", None),
    "probes": (v_probes, 0, "blackbox probe_success failures", None),
    "alerts": (v_alerts, 0, "firing Prometheus alerts", None),
    "updates": (v_updates, 0, "OS updates + per-app update decision", None),
    "ha": (v_ha, 0, "check | state <entity> | reload <domain>", None),
    "backlog": (v_backlog, 0, 'list | add <repo> "<t>" --verify CMD | reject | close <repo>#<n>', None),
    "diff": (v_hm, 0, "hm's sync.sh: runs on the host", None),
    "deploy": (v_hm, 0, "hm's sync.sh: runs on the host", None),
    "restart": (v_restart, 1, "<app>: restart through HMC", None),
    "claude": (v_claude, 1, "session [name] | list | stop <name>|all", None),
    "codex": (v_codex, 1, "session [name] | list | stop <name>|all", None),
    "stop": (v_stop, 2, "<app>: stop through HMC; /restart starts it", c_stop),
    "uninstall": (v_uninstall, 2, "<app> [keep|aside]: HMC uninstall, data kept", c_uninstall),
    "harestart": (v_harestart, 2, "full Home Assistant restart", c_harestart),
    "updatepods": (v_updatepods, 2, "<app> <tag>: HMC update, rolls back on failure", c_updatepods),
    "reboot": (v_reboot, 2, "reboot the host in 60s (/reboot cancel aborts, unconfirmed)", c_reboot),
}


def v_help(ctx: Ctx) -> str:
    by = {0: [], 1: [], 2: []}
    for n, (_, t, h, _) in VERBS.items():
        by[t].append(f"  /{n:<12} {h}")
    # Buttons cannot carry free text or a random token, so the typed-only forms are spelled out.
    tail = ("\n\ntype these (no button can carry the argument):"
            "\n  /ha state <entity_id>    e.g. /ha state sun.sun"
            f"\n  /logs <app> [n]          n defaults to {LOG_TAIL_DEFAULT}, max {LOG_TAIL_MAX}"
            "\n  /confirm <token>         answers a ⚠ command"
            "\n  /claude stop <name>      ends one session (or: /claude stop all; /codex the same)"
            "\n  /reboot cancel           aborts a pending reboot (no confirm)"
            '\n  /backlog add <repo> "<title>" --verify CMD')
    names = app_names(ctx)
    return ("ops: commands\n\nread-only\n" + "\n".join(sorted(by[0])) +
            "\n\nreversible (runs immediately)\n" + "\n".join(sorted(by[1])) +
            "\n\nconfirm required (reply /confirm <token>)\n" + "\n".join(sorted(by[2])) +
            "\n\n  /help         this menu\n" +
            (f"\napps: {', '.join(names)}" if names else "\napps: HMC did not answer") + tail)


def handle(ctx: Ctx, verb: str, args: list[str], user: str, channel: str = "telegram",
           token: str | None = None) -> dict:
    """{ok, out, confirm?}. Never raises: a failure is a sentence for the chat."""
    try:
        if verb == "help":
            return {"ok": True, "out": v_help(ctx)}
        if verb == "confirm":
            p = ctx.pending.pop(token, None) if token else None
            if not p:
                return {"ok": False, "out": "no such pending confirmation (or it expired)"}
            exp, v2, a2, ch2, u2 = p
            if (ch2, u2) != (channel, user):
                ctx.pending[token] = p          # the owner may still redeem it
                return {"ok": False, "out": "that confirmation belongs to a different channel/user"}
            if time.time() > exp:
                return {"ok": False, "out": "confirmation expired: re-issue the command"}
            scrub.log(f"[{channel}] {user} confirmed: {v2} {' '.join(a2)}")
            return {"ok": True, "out": f"[confirmed] {v2} {' '.join(a2)}\n\n{VERBS[v2][0](ctx, a2, user)}"}
        if verb not in VERBS:
            return {"ok": False, "out": f"unknown command '{verb}': /help for the menu"}
        fn, tier, _, check = VERBS[verb]
        if verb == "reboot" and args[:1] == ["cancel"]:
            tier = 0
        if tier == 2:
            if check:
                check(ctx, args)
            now = time.time()
            for k, v in list(ctx.pending.items()):
                if now > v[0]:
                    ctx.pending.pop(k, None)
            t = secrets.token_hex(3)
            ctx.pending[t] = (now + CONFIRM_TTL, verb, args, channel, user)
            return {"ok": True, "confirm": t,
                    "out": f"⚠️ {' '.join([verb] + args)} needs confirmation.\n"
                           f"Reply /confirm {t} within {CONFIRM_TTL}s."}
        scrub.log(f"[{channel}] {user} ran: {verb} {' '.join(args)}")
        return {"ok": True, "out": fn(ctx, args, user)}
    except ValueError as e:              # Unavailable is one
        return {"ok": False, "out": str(e)}
    except Exception as e:
        return {"ok": False, "out": f"ERROR: {type(e).__name__}: {scrub.scrub(str(e))[:300]}"}
