"""HMChatOps' HTTP surface: health, the contract document, the Forgejo hook and one status page.

HMChatOps runs only under HMC: the document declares `settings`, HMC
holds the values and this process pulls them (chatops/runtime.py). The ops chat, the operator and the
service addresses are the app's own plugin values instead (chatops/plugins.py): HMC draws them from
the app's menu (chatops/menu.py) and sends the admin's edits to the menu routes here, with its own
governor token. It keeps no account and decides no access: HMC's token is the only way in and its
`apps` claim is the level.

Every route but health, the contract document, static files and the hook authenticates itself
with an hm-access/1 token (`Authorization: Bearer` or HMC's `hm_access` cookie); the hook
authenticates with the webhook secret. Never move this into the reverse proxy: a WAN path
reaches the app past Traefik (hmkit blocks/architecture.md).

The Telegram poller is not here: it is the `bot` sidecar (`chatops.bot`), so a slow delivery or
a wedged hook cannot stall the commands. It pulls its own copy of the settings.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import hmstate, hook, menu, plugins, runtime, scrub, settings, sso

# hmkit 6.02.2 (contract §1 `icon`): HMC's tile and the phone cache the icon by URL, so the path
# carries the drawing's hash and moves when it does. StaticFiles ignores the query.
ICON = "static/icon.svg?v=" + hashlib.sha256((Path(__file__).parent / "static" / "icon.svg").read_bytes()).hexdigest()[:10]

VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
CONTRACT = "2.12"
APP = "hmchatops"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")
SECRET_HELP = {
    "HMCHATOPS_TG_TOKEN": "Telegram bot",
    "HMCHATOPS_WEBHOOK_SECRET": "Forgejo hook",
    "HMCHATOPS_HMC_TOKEN": "HMC ops API",
    "HMCHATOPS_HA_TOKEN": "Home Assistant",
    "HMCHATOPS_FORGE_TOKEN": "Forge issues",
}


def _tg_send(text: str, chat: str) -> None:
    """A feed line, silent and without link previews (hook.py says why)."""
    token = os.environ.get("HMCHATOPS_TG_TOKEN", "").strip()
    if not token or not chat:
        scrub.log("feed line dropped: no Telegram token or chat set")
        return
    body = urllib.parse.urlencode({
        "chat_id": chat, "text": text[:3500].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"),
        "parse_mode": "HTML", "disable_web_page_preview": "true", "disable_notification": "true"}).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=30) as r:
            if not json.loads(r.read()).get("ok"):
                scrub.log("tg send not ok")
    except Exception as e:
        scrub.log(f"tg send failed: {type(e).__name__}: {e}")


class NoGrant(Exception):
    """A valid person token without this app in its `apps` claim (hmkit governance.md, hmkit#540)."""


REGRANT = "hm_regrant"


class SignedOut(Exception):
    """No valid hm-access/1 token on the request (a person's answer is 401 or HMC's sign-in)."""


def create_app(data_dir: str | Path | None = None, jwks: dict | None = None, aud: str | None = None,
               base_path: str | None = None, send=None) -> FastAPI:
    scrub.guard_stderr()
    data_dir = Path(data_dir or os.environ.get("HMCHATOPS_DATA", "/data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    if jwks is None and os.environ.get("HMCHATOPS_HMC_JWKS"):
        jwks = json.loads(os.environ["HMCHATOPS_HMC_JWKS"])
    aud = aud or os.environ.get("HMCHATOPS_HMC_AUD")
    base = (os.environ.get("HMCHATOPS_BASE_PATH", "") if base_path is None else base_path).rstrip("/")
    if base not in ("", f"/{APP}"):
        raise SystemExit(f"HMCHATOPS_BASE_PATH must be empty or /{APP}")
    # HMChatOps runs only under HMC: without its keys nobody could sign in, so it
    # refuses to start rather than serve a page nobody can open.
    if not jwks or not aud:
        raise SystemExit("HMCHATOPS_HMC_JWKS and HMCHATOPS_HMC_AUD are required: HMChatOps runs only under HMC")
    plugins.use(data_dir)
    feed = send or (lambda text: _tg_send(text, (lambda v: v["tg_dev_chat"] or v["tg_chat"])(settings.values())))

    @asynccontextmanager
    async def lifespan(_):
        runtime.start()
        yield
        runtime.stop()

    app = FastAPI(title="HMChatOps", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    r = APIRouter()

    def person(request: Request) -> str:
        """The caller's `sub`. HMC's token is the only way in, from `Authorization: Bearer` or the
        `hm_access` cookie; the level is its `apps` claim, read on every request, so a change in
        HMC reaches the next one. No token is 401; a token without a hmchatops entry is 403. The
        governor's token (sub "hmc") is no person, and no route here is the governor's."""
        tok = sso.token_of(request)
        if not tok:
            raise SignedOut("sign in through HMC")
        verdict, claims = sso.verify(tok, jwks, aud, int(time.time()))
        if verdict != "valid":
            raise SignedOut(f"token {verdict}")
        if claims["sub"] == sso.GOVERNOR_SUB:
            raise HTTPException(403, "the governor's token is not a person's")
        if hmstate.level(claims, APP) is None:
            raise NoGrant("HMC has not given you access to HMChatOps")
        return claims["sub"]

    def governor(request: Request) -> str:
        """The menu's routes: HMC's governor token only (spec.md §4 Menu, *The app's side*); a person's is 403,
        whether the person may act was HMC's decision, made before it called. `X-HM-Actor` is only logged."""
        tok = sso.token_of(request)
        if not tok:
            raise SignedOut("sign in through HMC")
        verdict, claims = sso.verify(tok, jwks, aud, int(time.time()))
        if verdict != "valid":
            raise SignedOut(f"token {verdict}")
        if claims["sub"] != sso.GOVERNOR_SUB:
            raise HTTPException(403, "the governor's token is needed")
        return (request.headers.get("x-hm-actor") or "").strip()[:64] or sso.GOVERNOR_SUB

    @app.exception_handler(NoGrant)
    async def _no_grant(request: Request, e: NoGrant):
        """The `apps` claim is as old as `hm_access` (15 min), so a grant made after it was minted
        is missing. A browser page drops the token and goes through HMC sign-in once, which mints
        one with the current grants; the `hm_regrant` marker makes a second refusal the 403, never
        a loop. API, fetch, bearer and form callers keep the plain 403."""
        path = request.scope["path"]
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        page = (request.method in ("GET", "HEAD") and not path.startswith(f"{base}/api/")
                and "text/html" in request.headers.get("accept", "")
                and not request.headers.get("authorization", "").startswith("Bearer "))
        if page and REGRANT not in request.cookies:
            here = path + ("?" + request.url.query if request.url.query else "")
            resp = RedirectResponse("/_hmc/login?next=" + quote(here, safe="/"), 303)
            resp.set_cookie(REGRANT, "1", max_age=60, path=f"{base}/", httponly=True, secure=secure,
                            samesite="lax")
            resp.delete_cookie("hm_access", path="/", secure=secure, httponly=True, samesite="lax")
            return resp
        resp = JSONResponse({"detail": str(e)}, status_code=403)
        resp.delete_cookie(REGRANT, path=f"{base}/", secure=secure, httponly=True, samesite="lax")
        return resp

    @app.exception_handler(SignedOut)
    async def _signed_out(request: Request, e: SignedOut):
        """No valid token. A page goes to HMC's sign-in and comes back (303, spec §3); a script's
        fetch (no `text/html` in Accept) answers 401."""
        if request.method in ("GET", "HEAD") and "text/html" in request.headers.get("accept", ""):
            here = request.scope["path"] + ("?" + request.url.query if request.url.query else "")
            return RedirectResponse("/_hmc/login?next=" + quote(here, safe="/"), 303)
        return JSONResponse({"detail": str(e)}, status_code=401)

    @r.get("/healthz")
    def healthz():
        return {"ok": True, "version": VERSION}

    @r.get("/.well-known/hm-app.json")
    def contract():
        return {"contract": CONTRACT, "app": APP, "name": "HMChatOps", "version": VERSION,
                "base_path": base or "/", "icon": ICON, "health": "healthz",
                "managed_by": "hmc", "anonymous": False, "sso": {"accepts": "hm-access/1"},
                "storage": {"data": "/data"}, "settings": settings.items(), "menu": "api/menu",
                "bots": [{"id": "telegram", "settings": []}]}

    @r.get("/api/version")
    def version(_: str = Depends(person)):
        return {"app": APP, "version": VERSION}

    # --- the app's menu, contract 2.12 §4 Menu (menu.py): the governor's token only --------------------

    def saved(what: str, keys: tuple[str, ...], body: dict, who: str):
        if bad := menu.save(keys, body):
            return JSONResponse({"error": next(iter(bad.values())), "errors": {k: m for k, m in bad.items() if k}},
                                status_code=400)
        scrub.log(f"menu {what} saved by {who}")
        return {"ok": True, "message": "Saved. The bot uses it from its next message."}

    async def json_body(request: Request) -> dict:
        """A cross-site form cannot send this content type, which is the CSRF guard of every JSON write."""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Content-Type must be application/json")
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "not JSON")
        return body if isinstance(body, dict) else {}

    @r.get("/api/menu")
    def menu_nodes(_: str = Depends(governor)):
        return menu.menu()

    @r.get("/api/menu/plugins/telegram")
    def menu_telegram(_: str = Depends(governor)):
        return menu.telegram_state()

    @r.get("/api/menu/plugins/telegram/settings")
    def menu_telegram_values(_: str = Depends(governor)):
        return menu.form_values(menu.TELEGRAM)

    @r.post("/api/menu/plugins/telegram/settings")
    async def menu_telegram_save(request: Request, who: str = Depends(governor)):
        return saved("telegram", menu.TELEGRAM, await json_body(request), who)

    @r.get("/api/menu/plugins/addresses")
    def menu_addresses(_: str = Depends(governor)):
        return menu.addresses_state()

    @r.get("/api/menu/plugins/addresses/settings")
    def menu_addresses_values(_: str = Depends(governor)):
        return menu.form_values(menu.ADDRESSES)

    @r.post("/api/menu/plugins/addresses/settings")
    async def menu_addresses_save(request: Request, who: str = Depends(governor)):
        return saved("addresses", menu.ADDRESSES, await json_body(request), who)

    @r.post("/hook")
    async def forgejo_hook(request: Request):
        status, text = hook.receive(await request.body(), request.headers, feed)
        return PlainTextResponse(text, status_code=status)

    @r.get("/", response_class=HTMLResponse)
    def page(_: str = Depends(person)):
        """What is set up, as words: the bot and the feed degrade one integration at a time."""
        v = settings.values()
        rows = [("Ops chat", bool(v["tg_chat"])), ("Operator", bool(v["tg_user"])),
                ("Dev feed chat", bool(v["tg_dev_chat"]))]
        rows += [(label, bool(os.environ.get(k, "").strip())) for k, label in SECRET_HELP.items()]
        rows += [(settings.SETTINGS[k][2], bool(v[k])) for k in ("hmc_api", "prometheus", "ha_api", "forge_api")]
        items = "".join(f'<li><span class="state {"on" if ok else "off"}">{"set" if ok else "not set"}</span> '
                        f'{escape(label)}</li>' for label, ok in rows)
        return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>HMChatOps</title><link rel="stylesheet" href="{base}/static/tokens.css">'
                f'<link rel="stylesheet" href="{base}/static/hm-bar.css">'
                f'<link rel="stylesheet" href="{base}/static/app.css">'
                f'<script type="module" src="{base}/static/hm-bar.js"></script></head><body>'
                f'<hm-bar></hm-bar><main>'
                f'<h1>HMChatOps</h1><p>Run the house from Telegram. Plugins are set in HMC&rsquo;s page of this app, secrets in HMC.</p>'
                f'<ul class="states">{items}</ul><p class="muted">Version {escape(VERSION)}</p>'
                f'</main></body></html>')

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        resp = await call_next(request)
        if resp.headers.get("content-type", "").startswith("text/html"):
            resp.headers["Content-Security-Policy"] = CSP
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Referrer-Policy"] = "same-origin"
        return resp

    app.include_router(r, prefix=base)
    app.mount(f"{base}/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    return app
