"""HMC's sign-in for the suite: a throwaway Ed25519 key, its JWKS and the tokens a
test signs in with. The kit's reference issuer, never a real key.

The cookie path, not only the header: spec §3 "Test the cookie path, not only the header" (hmedia
6.01.0 tested only the header and every browser got 401)."""
from __future__ import annotations

import hmtoken

SEED = b"\x09" * 32
KID = "test"
AUD = "https://hmc.test/hmchatops"
JWKS = {"keys": [hmtoken.jwk(KID, hmtoken.public_key(SEED))]}


def token(sub: str, level: str | None = "admin", **kw) -> str:
    """A token for HMC person `sub`; `level` None leaves the `apps` claim without a hmchatops entry."""
    apps = {"hmchatops": level} if level else None
    return hmtoken.issue(SEED, KID, "hmc", AUD, sub, apps=apps, **kw)


def auth(sub: str, level: str | None = "admin") -> dict:
    return {"Authorization": "Bearer " + token(sub, level)}


def sign_in(client, sub: str = "boss", level: str | None = "admin"):
    """Sign `client` in as HMC person `sub` at `level` by HMC's cookie."""
    client.cookies.set("hm_access", token(sub, level))
    return client


def sign_out(client):
    client.cookies.delete("hm_access")
    return client
