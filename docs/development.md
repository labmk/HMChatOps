# Developing HMChatOps

## Setup

```
pip install -r requirements.txt -r requirements-dev.txt
python3 -m pytest -q
python3 vendor/hmkit/tools/deploy-check hm-deploy.json
```

## Tests

- Stand-in HMC, Prometheus, Home Assistant and forge servers (`tests/conftest.py`,
  `tests/hmc.py`): no network, no real chat, no person's data.
- `test_verbs.py` pins the command set, the tiers and that every keyboard button is a command.
- `test_scrub.py` pins what the scrub blanks.

## CI

`.github/workflows/ci.yml` runs on a pull request and on a push to main: the suite in
`python:3.13-slim`, deploy-check, then contract-check and mount-check at `/` and mounted, against
the vendored `mock-hmc`. On main it publishes `ghcr.io/labmk/hmchatops:v<VERSION
without dots>` with the `hm.deploy` label. The hmkit files it needs are pinned in `vendor/hmkit/`.

## Release

Move `VERSION` on every change (`hmkit/tools/version-check`), add one line to `CHANGELOG.md`.
The image tag is the version without dots.
