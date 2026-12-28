"""The HTTP surface: who may read what, the hook's signature, the settings HMC writes."""
import hashlib
import hmac
import json

from conftest import auth, sign_in
from hmc import token

from chatops import hook, settings

SECRET = "hook-secret-0123456789"


def test_health_and_contract_are_open_everything_else_is_not(client):
    assert client.get("/healthz").json()["ok"]
    doc = client.get("/.well-known/hm-app.json").json()
    assert doc["app"] == "hmchatops" and doc["contract"] == "2.12" and doc["managed_by"] == "hmc"
    assert doc["settings"] == settings.items() and "admin" not in doc and doc["menu"] == "api/menu"
    # contract 2.12: what the bot reads from is the app's own Plugins, never a setting
    assert [i["key"] for i in doc["settings"]] == ["hmc_api"]
    # hmkit 6.02.2: the icon path moves with the drawing, and still serves without a sign-in
    assert doc["icon"].startswith("static/icon.svg?v=") and client.get("/" + doc["icon"]).status_code == 200
    assert client.get("/").status_code == 401
    assert client.get("/", headers=auth("mikolas")).status_code == 200
    # the settings routes left with the 1.x contract
    assert client.get("/api/admin/config", headers=auth("hmc")).status_code == 404
    assert client.put("/api/admin/config", headers=auth("hmc"), json={}).status_code in (404, 405)


def test_identity_is_hmcs_token_and_its_apps_claim(client):
    """No token is 401 and HMC's sign-in for a page; a token with no hmchatops entry is 403; the
    governor is no person. The cookie is HMC's own, so it is tested as well as the header."""
    page = {"accept": "text/html"}
    r = client.get("/", headers=page, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/_hmc/login?next=/"
    assert client.get("/", headers={**page, "Authorization": "Bearer nonsense"}, follow_redirects=False).status_code == 303
    assert client.get("/api/version").status_code == 401                 # a script's fetch: no redirect
    assert client.get("/", headers=auth("anna", None)).status_code == 403
    assert client.get("/", headers=auth("hmc")).status_code == 403
    assert client.get("/", headers=auth("anna", "user")).status_code == 200
    sign_in(client, "anna", "user")
    assert client.get("/", headers=page).status_code == 200 and client.get("/api/version").status_code == 200
    sign_in(client, "anna", None)
    assert client.get("/api/version").status_code == 403


def test_the_page_says_what_is_set_up_never_a_value(client, monkeypatch):
    monkeypatch.setenv("HMCHATOPS_HA_TOKEN", "ha-value-0123456789")
    page = client.get("/", headers=auth("mikolas")).text
    assert "Home Assistant" in page and "ha-value" not in page and "not set" in page
    assert "-1001" not in page and "ha.local" not in page


def post(client, payload, event="push", sig=None, **headers):
    raw = json.dumps(payload).encode()
    good = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/hook", content=raw, headers={"X-Gitea-Event": event,
                                                      "X-Gitea-Signature": sig if sig is not None else good, **headers})


def test_the_hook_takes_only_a_signed_body(client, monkeypatch):
    monkeypatch.setenv("HMCHATOPS_WEBHOOK_SECRET", SECRET)
    push = {"repository": {"full_name": "labmk/HMC"}, "ref": "refs/heads/main",
            "pusher": {"username": "mikolas"}, "commits": [{"message": "fix: a thing\n\nbody"}]}
    assert post(client, push, sig="0" * 64).status_code == 403 and not client.sent
    assert post(client, push).status_code == 200
    assert client.sent == ["⬆ labmk/HMC@main: mikolas pushed 1 commit(s): fix: a thing"]
    r = client.post("/hook", content=b"{}", headers={"X-Gitea-Event": "push", "Authorization": SECRET})
    assert r.status_code == 200
    monkeypatch.delenv("HMCHATOPS_WEBHOOK_SECRET", raising=False)
    assert post(client, {}, sig="").status_code == 403          # no secret set: every delivery refused


def test_noisy_actions_answer_200_and_post_nothing(client, monkeypatch):
    monkeypatch.setenv("HMCHATOPS_WEBHOOK_SECRET", SECRET)
    r = post(client, {"action": "label_updated", "issue": {"number": 1}}, event="issues")
    assert r.status_code == 200 and not client.sent


def test_a_merged_pr_says_merged():
    p = {"action": "closed", "repository": {"full_name": "r"}, "pull_request": {"number": 3, "merged": True, "title": "t"}}
    assert hook.line("pull_request", p) == "⇄ r PR #3 merged: t"


def test_mounted_under_the_base_path(mounted):
    assert mounted.get("/hmchatops/healthz").status_code == 200
    assert mounted.get("/hmchatops/static/app.css").status_code == 200
    assert mounted.get("/healthz").status_code == 404


def test_a_page_without_a_grant_signs_in_once_more_then_is_refused(client):
    """A token older than the grant goes back to HMC once; only a second refusal is the 403."""
    page = {"accept": "text/html"}
    client.cookies.set("hm_access", token("stranger", None))
    r = client.get("/", headers=page, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/_hmc/login?next=")
    cookies = r.headers.get_list("set-cookie")
    assert any(c.startswith("hm_regrant=1") for c in cookies)
    assert any(c.startswith("hm_access=") and "Max-Age=0" in c for c in cookies)
    client.cookies.set("hm_access", token("stranger", None))
    r = client.get("/", headers=page, follow_redirects=False)
    assert r.status_code == 403 and "hm_regrant" not in client.cookies
