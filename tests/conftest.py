import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor" / "hmkit" / "tools"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from hmc import AUD, JWKS, auth, sign_in, token  # noqa: E402,F401  HMC's sign-in for the suite
from chatops import clients, plugins, runtime, verbs  # noqa: E402
from chatops.main import create_app  # noqa: E402

HMC_TOKEN = "hmc_" + "t" * 43
FORGE_TOKEN = "forge-token-0123456789"


class World:
    """Stand-ins for HMC's ops API, Prometheus, Home Assistant and the forge, behind
    clients.http. A route is (method, host, path with query) -> (status, body) or a function."""

    def __init__(self):
        self.calls, self.routes = [], {}
        self.ops = {}

    def on(self, method, host, path, status=200, body=None):
        self.routes[(method, host, path)] = (status, body if body is not None else {})

    def http(self, method, url, body=None, headers=None, timeout=30, what=""):
        u = urlsplit(url)
        path = u.path + (f"?{u.query}" if u.query else "")
        self.calls.append((method, u.netloc, path, body, dict(headers or {})))
        hit = self.routes.get((method, u.netloc, path))
        if hit is None:
            raise clients.Unavailable(f"{what or u.netloc} unreachable: ConnectionRefusedError")
        status, out = hit
        return out(body) if callable(out) else (status, out)


HMC, PROM, HA, FORGE = "hmc.local:8144", "prom.local:9091", "ha.local:8123", "forge.local"
VALUES = {"tg_chat": "-1001", "tg_user": "42", "tg_dev_chat": "-1002",
          "hmc_api": f"http://{HMC}", "prometheus": f"http://{PROM}", "ha_api": f"http://{HA}",
          "forge_api": f"https://{FORGE}", "forge_owner": "mikolas"}

APPS = [{"app": "hmtree", "owner": "hmc", "image": "reg/hmtree:v1", "tag": "v1", "state": "running",
         "busy": False, "containers": {"running": 1, "total": 1, "restarts": 0},
         "tags_available": ["v2"], "last_op": None},
        {"app": "grafana", "owner": "hmc", "image": "reg/grafana:12.1", "tag": "12.1", "state": "running",
         "busy": False, "containers": {"running": 1, "total": 1, "restarts": 7},
         "tags_available": [], "last_op": None},
        {"app": "traefik", "owner": "hand", "image": "traefik:v3.3", "tag": None, "state": "running",
         "busy": False, "containers": {"running": 1, "total": 1, "restarts": 0},
         "tags_available": [], "last_op": None}]


@pytest.fixture
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(clients, "http", w.http)
    monkeypatch.setenv("HMCHATOPS_HMC_TOKEN", HMC_TOKEN)
    monkeypatch.setenv("HMCHATOPS_HA_TOKEN", "ha-token-0123456789")
    monkeypatch.setenv("HMCHATOPS_FORGE_TOKEN", FORGE_TOKEN)
    w.on("GET", HMC, "/_hmc/api/ops/apps", body={"apps": APPS})
    return w


@pytest.fixture
def ctx(world, tmp_path):
    c = verbs.context(dict(VALUES), {})
    c.sleep = lambda s: None
    return c


SESSIONS = {"available": True,
            "providers": [{"id": "claude", "label": "Claude Code", "attach": "Claude app, Code tab"},
                          {"id": "codex", "label": "Codex", "attach": "SSH, then tmux attach"}],
            "sessions": [{"provider": "claude", "name": "ops", "remote_name": "box-ops", "state": "detached",
                          "age_s": 3720, "activity": "working"},
                         {"provider": "codex", "name": "c1", "remote_name": "$3", "state": "detached",
                          "age_s": 120, "activity": "idle"}],
            "errors": {}}


@pytest.fixture
def agents(world):
    """HMC's agent sessions routes: the listing, and start and stop
    recording (provider, op, body)."""
    seen, listing = [], json.loads(json.dumps(SESSIONS))
    world.on("GET", HMC, "/_hmc/api/ops/agents", body=listing)
    for p in ("claude", "codex"):
        for op in ("start", "stop"):
            world.on("POST", HMC, f"/_hmc/api/ops/agents/{p}/{op}",
                     body=lambda b, p=p, op=op: seen.append((p, op, b)) or (200, {"text": f"{op} {b.get('name')}", "sessions": []}))
    return seen, listing


@pytest.fixture(autouse=True)
def held(tmp_path):
    """What every test starts with: HMC's copy of its one setting (what runtime.start() would pull)
    and the plugin values in the data directory; a test that wants another value calls
    `runtime.use` or `plugins.put`."""
    runtime.use({"hmc_api": VALUES["hmc_api"]})
    plugins.use(tmp_path)
    plugins.save(VALUES)
    yield
    runtime.reset()
    plugins.use(None)


@pytest.fixture
def client(tmp_path):
    sent = []
    app = create_app(tmp_path, JWKS, AUD, send=sent.append)
    with TestClient(app) as c:
        c.sent = sent
        yield c


@pytest.fixture
def mounted(tmp_path):
    app = create_app(tmp_path, JWKS, AUD, base_path="/hmchatops", send=lambda t: None)
    with TestClient(app) as c:
        yield c
