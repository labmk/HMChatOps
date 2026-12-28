"""The hm.deploy label (contract 1.4 §9) ships no deployment's identity
(hmkit guardrails §2b): a value naming the app is one deployment's value, and
HMC's "shipped" answer would move another deployment onto it."""
import json

from conftest import ROOT

LABEL = json.loads((ROOT / "hm-deploy.json").read_text())


def test_the_label_ships_no_identity_and_matches_the_app():
    """One fixture, one question: is the label this image's own. The kit's reader runs on it in
    CI's deploy-check step, so it is not repeated here. The poller is a sidecar of the web image;
    every secret the label asks for is one scrub blanks from replies, so adding a secret without
    scrubbing it fails here."""
    from chatops import scrub
    for k, v in LABEL.get("env", {}).items():
        assert LABEL["name"] not in v.lower(), k
    assert LABEL["volumes"] == [{"name": "data", "mount": "/data"}]
    assert LABEL["env"]["HMCHATOPS_DATA"] == "/data"
    assert LABEL["sidecars"] == [{"name": "bot", "command": ["python", "-m", "chatops.bot"]}]
    assert {s["name"] for s in LABEL["secrets"]} == set(scrub.SECRETS)
