"""The Telegram poller: gates, the tree keyboard and the pickers, then `verbs.handle`.

It runs as the pod's `bot` sidecar (docs/architecture.md): the web container serves the hook, so a wedged webhook cannot stall the commands.

What it keeps, each for its reason:

- **Two gates.** The chat must be the ops chat and the sender the operator: in a group the chat
  id is no identity, anyone added inherits the surface. A refused command says so in the chat,
  so other members do not take the bot for down; the dev chat (where the hook posts with this
  same token) is ignored quietly.
- **Its own bot token**, never Home Assistant's: Telegram allows one `getUpdates` consumer per
  token, and two pollers steal each other's updates. The poller stays idle while
  `HMCHATOPS_TG_TOKEN` is empty.
- **Nothing queued is replayed**: the first poll skips what arrived while the bot was down.
- **reply_markup goes form-encoded as a JSON string**: as a nested object in a JSON body it is
  accepted with ok:true and silently ignored.
- **Privacy mode** is on by default: in a group only commands, replies and mentions arrive, so the
  group labels on the keyboard work only once privacy is disabled in BotFather.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import plugins, runtime, scrub, settings, verbs

MAIN = "◀ Main Menu"
BACK = [MAIN, "/help"]
MENUS = {
    "main": [["🖥 OS", "📊 Mon&Diag"], ["📦 Pods", "🤖 Agents"], ["🏠 HA", "/help"]],
    "🖥 OS": [["/status", "/disk"], ["/updates"], ["⚠ /reboot", "/reboot cancel"], BACK],
    "📊 Mon&Diag": [["/probes", "/alerts"], ["/diff"], BACK],
    "📦 Pods": [["/pods", "/logs"], ["/restart", "/updatepods"], ["⚠ /stop", "⚠ /uninstall"], BACK],
    "🤖 Agents": [["/claude session", "/claude list"], ["/claude stop", "/backlog"],
                  ["/codex session", "/codex list"], ["/codex stop"], BACK],
    "🏠 HA": [["/ha check", "/ha reload"], ["⚠ /harestart"], BACK],
}
FIRST_COPY_WAIT = 30
NEEDS_APP = {"restart", "stop", "updatepods", "logs", "uninstall"}
# Telegram's keyboards on a phone turn straight quotes into curly ones; shlex knows only straight.
_QUOTES = str.maketrans({"“": '"', "”": '"', "„": '"', "«": '"', "»": '"', "‘": "'", "’": "'"})


# The bot wears the app's icon: the icon as Telegram takes a profile photo.
PHOTO = Path(__file__).with_name("static") / "bot.jpg"


def ensure_photo(token: str, marks: Path, upload=None) -> bool:
    """setMyProfilePhoto with PHOTO, a static photo uploaded in multipart as attach://icon, once per token
    and photo: `marks` keeps "<token sha>:<photo sha>" of the photo last set. Run at the bot's start, so
    at enroll and for a bot connected before. Whether it was set now; a refusal is asked again at the
    next start. `upload(url, body, content_type) -> dict` is the network (tests replace it)."""
    if not PHOTO.exists():
        return False
    jpg = PHOTO.read_bytes()
    mark = f"{hashlib.sha256(token.encode()).hexdigest()[:12]}:{hashlib.sha256(jpg).hexdigest()[:12]}"
    if marks.exists() and marks.read_text().strip() == mark:
        return False
    b = "hmchatops" + hashlib.sha256(jpg).hexdigest()[:16]
    body = (f'--{b}\r\nContent-Disposition: form-data; name="photo"\r\n\r\n'
            + json.dumps({"type": "static", "photo": "attach://icon"})
            + f'\r\n--{b}\r\nContent-Disposition: form-data; name="icon"; filename="icon.jpg"\r\n'
              "Content-Type: image/jpeg\r\n\r\n").encode() + jpg + f"\r\n--{b}--\r\n".encode()
    try:
        ok = (upload or _upload)(f"https://api.telegram.org/bot{token}/setMyProfilePhoto", body,
                                 f"multipart/form-data; boundary={b}").get("ok")
    except (OSError, ValueError):
        ok = False
    if ok:
        marks.write_text(mark + "\n")
    return bool(ok)


def _upload(url: str, body: bytes, content_type: str) -> dict:
    req = urllib.request.Request(url, data=body, headers={"Content-Type": content_type})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"ok": False, "error_code": e.code}


class Bot:
    def __init__(self, token: str, post=None):
        self.token = token
        self.api = f"https://api.telegram.org/bot{token}"
        self.menu = "main"
        self.pending: dict = {}
        self._post = post or self._http_post

    # -- settings, read per update so a change in HMC lands without a restart
    def cfg(self) -> dict:
        return settings.values()

    def ctx(self) -> verbs.Ctx:
        return verbs.context(self.cfg(), self.pending)

    # -- Telegram
    def _http_post(self, method: str, data: dict, timeout: int = 30) -> dict:
        body = urllib.parse.urlencode(data).encode()
        try:
            with urllib.request.urlopen(f"{self.api}/{method}", body, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read())
            except ValueError:
                return {"ok": False, "error_code": e.code}

    def send(self, text: str, keys=None, chat: str | None = None) -> None:
        """Telegram caps a message at 4096 characters. A multi-line reply goes in <pre> so tables
        line up; a one-liner goes plain."""
        text = scrub.scrub(text)
        body = esc(text if len(text) < 3500 else text[:3500] + "\n… (truncated)")
        body = f"<pre>{body}</pre>" if ("\n" in text or len(text) > 80) else body
        data = {"chat_id": chat or self.cfg()["tg_chat"], "text": body, "parse_mode": "HTML"}
        if keys is not None:
            data["reply_markup"] = json.dumps({"keyboard": keys, "resize_keyboard": True,
                                               "is_persistent": True})
        try:
            r = self._post("sendMessage", data)
            if not r.get("ok"):
                scrub.log(f"tg send not ok: {str(r)[:200]}")
        except Exception as e:
            scrub.log(f"tg send failed: {type(e).__name__}: {e}")

    def ask(self, verb: str, args: list[str], who: str, token: str | None = None) -> dict:
        return verbs.handle(self.ctx(), verb, args, who, "telegram", token)

    def agents_menu(self) -> tuple[str, list]:
        """The Agents group from what HMC says this host offers: a house without Codex sees no
        Codex buttons, one without a sessions backend sees only /backlog. HMC down: all of them."""
        provs = verbs.agent_providers(self.ctx())
        if provs is None:
            return "🤖 Agents: pick a command (HMC did not answer).", MENUS["🤖 Agents"]
        rows = [r for p in provs for r in ([f"/{p} session", f"/{p} list"], [f"/{p} stop"])]
        note = "" if provs else " No agent sessions on this host."
        return f"🤖 Agents: pick a command.{note}", rows + [["/backlog"], BACK]

    def handle(self, text: str, who: str) -> None:
        text = text.strip()
        if not text:
            return
        if text == MAIN:
            self.menu = "main"
            self.send("Main menu: pick a group.", MENUS["main"])
            return
        if text in MENUS:
            self.menu = text
            if text == "🤖 Agents":
                self.send(*self.agents_menu())
            else:
                self.send(f"{text}: pick a command.", MENUS[text])
            return
        # The ⚠ marker comes off BEFORE the prefix check, or every warning button is dropped.
        text = text.lstrip("⚠ ").strip()
        if not text or text[0] not in "!/":
            return
        try:
            parts = shlex.split(text[1:].translate(_QUOTES))
        except ValueError:
            parts = text[1:].split()
        if not parts:
            return
        verb, args = parts[0].lower().split("@")[0], parts[1:]   # Telegram appends @botname in groups

        if verb in ("start", "menu"):
            self.menu = "main"
            self.send("ops: pick a group, or type a command (e.g. /restart hmtree, "
                      "/confirm <token>).", MENUS["main"])
            return
        if verb in NEEDS_APP and not args:
            names = verbs.app_names(self.ctx())
            if names:
                rows = [[f"/{verb} {n}" for n in names[i:i + 2]] for i in range(0, len(names), 2)]
                self.send(f"/{verb}: pick an app:", rows + [BACK])
                return
        if verb in ("claude", "codex") and args == ["stop"]:
            # The rows come from HMC as data; the listing above the buttons says which is working
            # (ccgram's dashboard), so a busy session is not stopped by a mis-tap on its neighbour.
            names = verbs.agent_names(self.ctx(), verb)
            if names:
                rows = [[f"/{verb} stop {n}" for n in names[i:i + 2]] for i in range(0, len(names), 2)]
                listing = self.ask(verb, ["list"], who).get("out", "")
                self.send(f"/{verb} stop: pick a session:\n\n{listing}", rows + [[f"/{verb} stop all"], BACK])
                return
            self.send(self.ask(verb, ["list"], who).get("out", "agent sessions unavailable"))
            return
        if verb == "ha" and args == ["reload"]:
            rows = [[f"/ha reload {d}" for d in verbs.HA_DOMAINS[i:i + 2]]
                    for i in range(0, len(verbs.HA_DOMAINS), 2)]
            self.send("/ha reload: pick a domain (the config check runs first):", rows + [BACK])
            return
        if verb == "confirm":
            r = self.ask("confirm", [], who, token=args[0] if args else None)
        else:
            r = self.ask(verb, args, who)
        self.send(r.get("out", "(no output)"), MENUS.get(self.menu, MENUS["main"]))

    def update(self, upd: dict) -> None:
        """One update through the two gates."""
        c = self.cfg()
        chat, operator, dev = c["tg_chat"], c["tg_user"], c["tg_dev_chat"]
        msg = upd.get("message") or upd.get("edited_message") or {}
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        if not chat or chat_id != chat:
            if chat_id and chat_id != dev:
                scrub.log(f"IGNORED message from non-allowlisted chat id={chat_id}")
            elif not chat_id:
                # Privacy mode drops plain text in groups, so a new group's id is found from any
                # update shape: add the bot and read this line.
                for k in ("my_chat_member", "chat_member", "channel_post", "callback_query"):
                    ch = (upd.get(k) or {}).get("chat") or ((upd.get(k) or {}).get("message") or {}).get("chat") or {}
                    if ch.get("id") is not None:
                        scrub.log(f"SEEN {k} from chat id={ch['id']} type={ch.get('type')}")
                        break
            return
        sender = str((msg.get("from") or {}).get("id", ""))
        if not operator or sender != operator:
            scrub.log(f"REFUSED command from user id={sender} in chat {chat_id}")
            if msg.get("text", "").startswith("/"):
                self.send("not authorised: this bot takes commands from the operator only.")
            return
        if msg.get("text"):
            self.handle(msg["text"], sender)

    def run(self) -> None:
        offset = None
        try:
            r = self._post("getUpdates", {"timeout": 0})
            if r.get("result"):
                offset = r["result"][-1]["update_id"] + 1
        except Exception as e:
            scrub.log(f"initial getUpdates failed: {type(e).__name__}: {e}")
        if self.cfg()["tg_chat"]:
            self.send("ops online: pick a group.", MENUS["main"])
        while True:
            try:
                data = {"timeout": 30, **({"offset": offset} if offset is not None else {})}
                r = self._post("getUpdates", data, timeout=60)
                if not r.get("ok"):
                    # 409 = another consumer polls this token. Loud: it silently breaks
                    # whichever consumer loses the race.
                    scrub.log(f"getUpdates not ok: {str(r)[:200]}")
                    time.sleep(10)
                    continue
                for upd in r.get("result", []):
                    offset = upd["update_id"] + 1
                    self.update(upd)
            except TimeoutError:
                continue
            except Exception as e:
                scrub.log(f"poll error: {type(e).__name__}: {e}")
                time.sleep(5)


def esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> None:
    scrub.guard_stderr()
    data = Path(os.environ.get("HMCHATOPS_DATA", "/data"))
    data.mkdir(parents=True, exist_ok=True)
    plugins.use(data)     # the ids and addresses the web container saves in Plugins; read on every update
    token = os.environ.get("HMCHATOPS_TG_TOKEN", "").strip()
    if not token:
        # Idle, not exiting: a sidecar that exits is restarted forever, and an empty token is
        # a valid state (a house without the bot, or another poller holding the token).
        scrub.log("hmchatops bot idle: HMCHATOPS_TG_TOKEN is not set")
        while True:
            time.sleep(3600)
    # This container pulls its own copy of the settings: a pod's containers share no
    # memory, and the web container's copy is not reachable from here.
    try:
        runtime.start()
    except RuntimeError as e:
        raise SystemExit(f"hmchatops bot: {e}")
    # Not forever: the values are read per update, so HMC's address is used once its copy lands. The
    # gates read the plugin file and work without HMC.
    if not runtime.wait_copied(FIRST_COPY_WAIT):
        scrub.log(f"hmchatops bot: no copy from HMC after {FIRST_COPY_WAIT} s, starting on what is held")
    c = settings.values()
    scrub.log(f"hmchatops bot starting, ops chat={c['tg_chat'] or '(unset)'}, "
              f"dev chat={c['tg_dev_chat'] or '(unset: the feed shares the ops chat)'}")
    if ensure_photo(token, data / "telegram-photo"):
        scrub.log("hmchatops bot: profile photo set to the app's icon")
    Bot(token).run()


if __name__ == "__main__":
    sys.exit(main())
