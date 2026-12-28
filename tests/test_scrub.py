"""What leaves the house: the cases the scrub is pinned against."""
import io
import sys

from chatops import scrub


def test_prefixed_keywords_are_caught():
    for line in ("DB_PASSWORD=hunter2hunter2", "PGPASSWORD: hunter2hunter2", 'IMMICH_API_KEY="abcdef123456"'):
        assert "hunter2" not in scrub.scrub(line) and "abcdef123456" not in scrub.scrub(line), line


def test_shapes_we_do_not_own():
    out = scrub.scrub("Authorization: Bearer abcdefghijklmnop eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJ4.c2lnbmF0dXJl "
                      "mongodb://user:pw@host/db hmc_" + "a" * 43)
    assert "abcdefghijklmnop" not in out and "eyJzdWIi" not in out and "pw@" not in out and "a" * 43 not in out


def test_our_own_secret_values_by_exact_match(monkeypatch):
    monkeypatch.setenv("HMCHATOPS_FORGE_TOKEN", "plainvalue-no-keyword")
    assert scrub.scrub("a plainvalue-no-keyword b") == "a <secret> b"


def test_stderr_never_carries_a_bot_token(monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stderr", buf)
    scrub.guard_stderr()
    sys.stderr.write("ConnectionError: https://api.telegram.org/bot123456789:" + "Z" * 35 + "/getUpdates\n")
    assert "Z" * 35 not in buf.getvalue() and "<token>" in buf.getvalue()
