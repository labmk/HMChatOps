# HMChatOps architecture

## Context

- **Telegram**: the bot long-polls the Bot API and replies there. A third-party cloud, so
  everything sent is scrubbed.
- **HMC** installs and runs it, holds its secrets and the pod's own address, draws the app's menu,
  issues the sign-in token, and is
  the only path to the host: apps, host state, power, updates and agent sessions go through HMC's
  ops API with a scoped token.
- **Prometheus** answers probes and alerts. **Home Assistant** answers check, state, reload and
  restart. **The forge** holds the backlog and sends the dev feed's webhooks.

## Building blocks

One image, two containers.

| Container | Command | Does |
|---|---|---|
| `app` | `uvicorn chatops.main:create_app` | health, the contract document, `POST /hook`, one status page |
| `bot` (sidecar) | `python -m chatops.bot` | polls Telegram, the gates, the keyboard, the commands |

The hook has its own container so a slow delivery cannot stall the commands.

| Module | Does |
|---|---|
| `verbs.py` | The command table: name, tier, help, pre-confirm check; `/help` is generated from it |
| `bot.py` | Poller, gates, keyboard groups, pickers |
| `hook.py` | Forgejo webhook to one chat line, HMAC-checked |
| `clients.py` | HTTP clients for HMC, Prometheus, Home Assistant, the forge |
| `scrub.py` | Secret blanking for replies and stderr |
| `main.py`, `sso.py` | HTTP surface; token verification |
| `settings.py`, `runtime.py`, `hmstate.py` | The one reader of the values; the declared settings; the copy pulled from HMC |
| `plugins.py`, `menu.py` | The plugin file; the Plugins nodes HMC draws and the routes they call |

## Commands

| Command | Source | HMC scope or credential |
|---|---|---|
| status, disk | ops `host`, `space` | `host.read` |
| pods, logs | ops `apps`, `apps/<app>/logs` | `apps.read` |
| updates | ops `host/updates`, `updates` | `host.read`, `apps.read` |
| restart, stop, updatepods, uninstall | ops `apps/<app>/{restart,stop,update,uninstall}` | `apps.restart`, `apps.update`, `apps.remove` |
| reboot, reboot cancel | ops `host/{reboot,cancel}` | `host.power` |
| claude, codex | ops `agents`, `agents/<provider>/{start,stop}` | `agents` |
| probes, alerts | Prometheus `query`, `alerts` | none |
| ha, harestart | Home Assistant REST | HA token |
| backlog | Forgejo API | forge token |
| diff, deploy | none | answered with where they run |

Rules the table keeps:

- No shell and no free text into a command. An app name is checked against HMC's list, an
  entity, domain, repo, tag and session name against a pattern.
- Tier 0 reads, tier 1 is reversible and runs at once, tier 2 returns a one-time token valid
  60 s for the same channel and sender. Arguments are checked before a token is issued.
- Undoing is never tier 2: `/reboot cancel` must fit inside the reboot's delay.
- What a listing prints is what the command takes back.
- An HMC operation is followed until done or 240 s, then handed back.
- Only apps HMC owns are acted on.

## Gates

1. The chat must be the ops chat. Other chats are ignored and logged; the dev chat silently.
2. The sender must be the configured user id: in a group the chat id is no identity. A refused
   command is answered, so others do not think the bot is down.

Messages queued while the bot was down are skipped at start. `reply_markup` is sent form-encoded
as a JSON string: as a nested JSON object Telegram ignores it.

## Data and storage

No database. The plugin values (ops chat, operator, dev chat, the Prometheus, Home Assistant and
Forge addresses) are the app's own: `plugins.json` in the `data` volume, written by the web
container with a rename, read by the bot sidecar on every update. They are ids and addresses, not
credentials, so nothing is sealed; the tokens stay deploy secrets in HMC. The one setting left in
HMC, the pod's address of HMC, is pulled by long poll in each container and lives in memory.
Confirm tokens live in the bot's memory and end with it.

## Interfaces (hm contract)

- Contract document at `/.well-known/hm-app.json`: `settings` and `menu`, no account menu. The
  menu is one top-level group placed under Plugins with Telegram and Addresses, each a facts node
  and a form. Its routes take HMC's governor token only; a person's token is refused, because HMC
  already decided whether the person may act. A form's write is JSON and is checked by the rules
  the bot's reader applies, answering 400 with the field's message.
- Deploy label `hm-deploy.json`: uid 10149, read-only root, 128 Mi, sidecar `bot`, optional
  secrets.
- Identity: HMC's token (`Authorization: Bearer` or the `hm_access` cookie); the level comes from
  its `apps` claim. No token is 401, no grant 403, a signed-out page goes to HMC's sign-in. The
  hook authenticates by the webhook secret.

## Quality rules

- The app authenticates every route itself: a WAN path reaches it past the proxy.
- Its own bot token, never Home Assistant's: one poller per token.
- A setting the code does not accept (a non-numeric chat id) reads as unset, never as an id.
- Logs are capped and scrubbed twice: HMC blanks the app's own secrets, this app its own and
  every secret-shaped string. Every stderr line passes the bot-token pattern.
- The hook answers 200 to a filtered event, so ignored does not look broken in the forge.
