"""The allowlist against stand-in services: every verb answers, the tiers hold, and nothing
reaches a service the verb does not name."""
import time

from conftest import FORGE, HA, HMC, PROM

from chatops import verbs

OPS = "/_hmc/api/ops"


def run(ctx, verb, *args, user="42", channel="telegram", token=None):
    return verbs.handle(ctx, verb, list(args), user, channel, token)


def test_every_verb_answers(ctx, world, agents):
    """The Part C verify in miniature: each name in VERBS returns a sentence, never a traceback."""
    world.on("GET", HMC, f"{OPS}/host", body={"pending": None, "values": {
        "up": "3d 4h", "loadavg": "0.50 0.25 0.10", "mem": "4 GiB free of 32 GiB",
        "root": "100 GiB free of 500 GiB", "scheduled": "nothing"}})
    world.on("GET", HMC, f"{OPS}/space", body={"values": {"filesystems": "/ 20 % full", "images": "x",
                                                          "apps": "hmtree 1 GiB", "journal": "1 GiB",
                                                          "measured": "today", "last_cleanup": "never"}})
    world.on("GET", HMC, f"{OPS}/host/updates", body={"manager": "zypper", "count": 4})
    world.on("GET", HMC, f"{OPS}/updates", body={"looked": time.time() - 120, "apps": [
        {"app": "hmtree", "decision": "update", "running": "v1", "newest": "v2", "reason": "minor"}]})
    world.on("GET", HMC, f"{OPS}/apps/hmtree/logs?lines=40", body={"lines": ["started"]})
    world.on("GET", PROM, "/api/v1/query?query=probe_success", body={"status": "success", "data": {
        "result": [{"metric": {"instance": "hmtree"}, "value": [0, "1"]}]}})
    world.on("GET", PROM, "/api/v1/alerts", body={"status": "success", "data": {"alerts": []}})
    world.on("POST", HA, "/api/config/core/check_config", body={"result": "valid"})
    world.on("GET", FORGE, "/api/v1/repos/issues/search?state=open&type=issues&owner=mikolas&limit=50&page=1",
             body=[{"number": 7, "title": "a thing", "repository": {"name": "HMC"}}])
    world.on("POST", HMC, f"{OPS}/apps/hmtree/restart", 202, {"op": 5})
    world.on("GET", HMC, f"{OPS}/apps/hmtree/operations/5", body={"state": "ok", "detail": "restarted"})
    world.on("POST", HMC, f"{OPS}/host/cancel", body={"cancelled": None})
    args = {"logs": ["hmtree"], "restart": ["hmtree"], "claude": ["list"], "codex": ["list"],
            "stop": ["hmtree"], "uninstall": ["hmtree"], "updatepods": ["hmtree", "v2"]}
    for verb in verbs.VERBS:
        r = run(ctx, verb, *args.get(verb, []))
        assert r["ok"], (verb, r["out"])
        assert r["out"] and "ERROR" not in r["out"], verb
        assert ("confirm" in r) == (verbs.VERBS[verb][1] == 2), verb
    assert "OS updates pending: 4 (zypper)" in run(ctx, "updates")["out"]
    assert "/updatepods hmtree v2" in run(ctx, "updates")["out"]


def test_pods_flags_a_restart_loop(ctx):
    out = run(ctx, "pods")["out"]
    assert "grafana" in out and "restarting?" in out.split("grafana", 1)[1].splitlines()[0]
    assert "restarting?" not in out.split("hmtree", 1)[1].splitlines()[0]


def test_a_tier_two_verb_waits_for_its_own_confirm(ctx, world):
    world.on("POST", HMC, f"{OPS}/apps/hmtree/stop", 202, {"op": 9})
    world.on("GET", HMC, f"{OPS}/apps/hmtree/operations/9", body={
        "state": "ok", "detail": "stopped; restart starts it again", "from_image": "a", "to_image": "a"})
    r = run(ctx, "stop", "hmtree")
    tok = r["confirm"]
    assert not [c for c in world.calls if c[0] == "POST"]
    other = run(ctx, "confirm", user="99", token=tok)
    assert not other["ok"] and "different" in other["out"]
    done = run(ctx, "confirm", token=tok)
    assert done["ok"] and "stop -> ok" in done["out"] and "stopped" in done["out"]
    assert not run(ctx, "confirm", token=tok)["ok"]              # once only


def test_a_confirm_expires(ctx, monkeypatch):
    tok = run(ctx, "stop", "hmtree")["confirm"]
    later = time.time() + verbs.CONFIRM_TTL + 1
    monkeypatch.setattr(verbs.time, "time", lambda: later)
    assert "expired" in run(ctx, "confirm", token=tok)["out"]


def test_arguments_are_checked_before_a_token(ctx):
    r = run(ctx, "updatepods", "hmtree")
    assert not r["ok"] and "confirm" not in r and "available: v2" in r["out"]
    assert "confirm" not in run(ctx, "stop", "nope")
    assert "app required" in run(ctx, "stop", "../etc")["out"]
    assert "data must be keep or aside" in run(ctx, "uninstall", "hmtree", "wipe")["out"]
    assert not ctx.pending


def test_a_hand_unit_is_named_not_touched(ctx, world):
    r = run(ctx, "restart", "traefik")
    assert not r["ok"] and "hand unit" in r["out"]
    assert not [c for c in world.calls if c[0] == "POST"]


def test_reboot_is_scheduled_and_cancel_needs_no_confirm(ctx, world, agents):
    world.on("GET", HMC, f"{OPS}/host", body={"pending": None, "values": {}})
    world.on("POST", HMC, f"{OPS}/host/reboot", body={"action": "reboot", "at": 0, "delay": 60})
    world.on("POST", HMC, f"{OPS}/host/cancel", body={"cancelled": "reboot"})
    out = run(ctx, "confirm", token=run(ctx, "reboot")["confirm"])["out"]
    assert "REBOOTING in 60s" in out and "ops " in out.split("will be lost:")[1]
    r = run(ctx, "reboot", "cancel")
    assert r["ok"] and "confirm" not in r and "reboot cancelled" in r["out"]
    # a second reboot, while one is pending, is refused before a token
    world.on("GET", HMC, f"{OPS}/host", body={"pending": {"action": "reboot", "at": time.time() + 30}})
    r = run(ctx, "reboot")
    assert not r["ok"] and "already" in r["out"] and "confirm" not in r


def test_logs_are_capped_and_scrubbed(ctx, world, monkeypatch):
    monkeypatch.setenv("HMCHATOPS_TG_TOKEN", "123456789:" + "A" * 35)
    world.on("GET", HMC, f"{OPS}/apps/hmtree/logs?lines=200", body={"lines": [
        "DB_PASSWORD=hunter2hunter2", "GET /assets/token-list.js", "bot 123456789:" + "A" * 35]})
    out = run(ctx, "logs", "hmtree", "5000")["out"]
    assert "capped at 200" in out and "hunter2" not in out and "A" * 35 not in out
    assert "token-list.js" in out


def test_ha_reload_runs_the_check_first(ctx, world):
    world.on("POST", HA, "/api/config/core/check_config", body={"result": "invalid", "errors": "bad yaml"})
    out = run(ctx, "ha", "reload", "automation")["out"]
    assert "refusing reload" in out and "bad yaml" in out
    assert not [c for c in world.calls if c[2] == "/api/services/automation/reload"]
    assert "usage" in run(ctx, "ha", "state", "not an entity")["out"]


def test_backlog_add_and_close(ctx, world):
    world.on("GET", FORGE, "/api/v1/repos/labmk/HMC/labels", body=[{"id": 3, "name": "todo"}])
    world.on("POST", FORGE, "/api/v1/repos/labmk/HMC/issues", 201,
             {"number": 12, "title": "a b", "html_url": "u"})
    world.on("PATCH", FORGE, "/api/v1/repos/labmk/HMC/issues/12", body={})
    world.on("POST", FORGE, "/api/v1/repos/labmk/HMC/issues/12/comments", 201, {})
    assert "--verify" in run(ctx, "backlog", "add", "HMC", "a b")["out"]
    out = run(ctx, "backlog", "add", "HMC", "a b", "--verify", "true")["out"]
    assert out.startswith("opened HMC#12")
    body = next(c[3] for c in world.calls if c[0] == "POST" and c[2].endswith("/issues"))
    assert body["labels"] == [3] and "**verify:**" in body["body"]
    assert run(ctx, "backlog", "close", "HMC#12", "done")["out"] == "closed HMC#12"
    assert "usage" in run(ctx, "backlog", "close", "../x#1")["out"]


def test_a_service_down_or_unset_is_a_sentence(ctx, world):
    world.routes.clear()
    r = run(ctx, "pods")
    assert not r["ok"] and "unreachable" in r["out"] and "Traceback" not in r["out"]
    ctx.prom = None
    assert "set its address in HMC" in run(ctx, "probes")["out"]


def test_the_token_never_rides_in_a_url(ctx, world):
    run(ctx, "pods")
    m, host, path, _, headers = world.calls[-1]
    assert headers["Authorization"].endswith("t" * 43) and "t" * 43 not in path


def test_agent_list_is_drawn_from_rows_and_scrubbed(ctx, agents):
    seen, listing = agents
    listing["sessions"][0]["remote_name"] = "hmc_" + "x" * 40
    out = run(ctx, "claude", "list")["out"]
    assert "ops" in out and "1h2m" in out and "working" in out and "c1" not in out
    assert "x" * 40 not in out and "Claude app, Code tab" in out
    assert "c1" in run(ctx, "codex", "list")["out"]


def test_agent_start_and_stop_go_to_hmc(ctx, agents):
    seen, _ = agents
    assert run(ctx, "claude", "session", "n1")["out"] == "start n1"
    assert run(ctx, "codex", "session")["out"] == "start None"
    for spelling in ("ops", "box-ops", "4242.hmrc-ops"):
        run(ctx, "claude", "stop", spelling)
        assert seen[-1] == ("claude", "stop", {"name": "ops"}), spelling
    run(ctx, "codex", "stop", "$3")
    assert seen[-1] == ("codex", "stop", {"name": "c1"})
    run(ctx, "claude", "stop", "all")
    assert seen[-1] == ("claude", "stop", {"name": "all"})
    n = len(seen)
    assert "no session matching" in run(ctx, "claude", "stop", "nope")["out"] and len(seen) == n
    assert "name:" in run(ctx, "claude", "session", "a b")["out"] and len(seen) == n
    assert run(ctx, "claude")["out"].startswith("usage: /claude session")


def test_agent_refusal_and_a_host_without_sessions(ctx, world, agents):
    world.on("POST", HMC, f"{OPS}/agents/claude/stop", 409, {"error": "session 'ops' did NOT stop"})
    assert run(ctx, "claude", "stop", "ops")["out"] == "claude stop: session 'ops' did NOT stop"
    world.on("GET", HMC, f"{OPS}/agents", body={"available": False, "providers": [], "sessions": [], "errors": {}})
    assert "no agent sessions on this host" in run(ctx, "claude", "list")["out"]
    world.on("GET", HMC, f"{OPS}/agents", body={"available": True, "providers": [{"id": "claude"}],
                                                "sessions": [], "errors": {}})
    assert run(ctx, "codex", "list")["out"] == "codex is not installed on this host"
    assert run(ctx, "claude", "list")["out"] == "no claude sessions running"


def test_help_lists_every_verb_and_the_apps(ctx):
    out = run(ctx, "help")["out"]
    assert all(f"/{v}" in out for v in verbs.VERBS) and "apps: grafana, hmtree, traefik" in out


def test_the_verb_set_and_every_keyboard_button_are_the_house_commands():
    """The household's ChatOps surface (docs/user.md): a change to how settings are read
    must not add, drop or re-tier a command, nor leave a button that answers 'unknown command'."""
    from chatops import bot
    assert {n: t for n, (_, t, _, _) in verbs.VERBS.items()} == {
        "status": 0, "pods": 0, "logs": 0, "disk": 0, "probes": 0, "alerts": 0, "updates": 0, "ha": 0,
        "backlog": 0, "diff": 0, "deploy": 0, "restart": 1, "claude": 1, "codex": 1, "stop": 2,
        "uninstall": 2, "harestart": 2, "updatepods": 2, "reboot": 2}
    buttons = {b.lstrip("⚠ ").split()[0][1:] for rows in bot.MENUS.values() for row in rows for b in row
               if b.lstrip("⚠ ").startswith("/")}
    assert buttons <= set(verbs.VERBS) | {"help"} and {"pods", "claude", "codex", "harestart"} <= buttons
