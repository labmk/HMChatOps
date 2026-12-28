# Running HMChatOps

## Install

From HMC's App Store. The image carries `hm.deploy` and `hm-deploy.json`. HMC puts
`HMCHATOPS_HMC_URL` and `HMCHATOPS_HMC_APP_KEY` in the pod; without them the app refuses to
start.

## Configuration

**Plugins** (HMC's page of the app, Plugins; the app's own menu): the values the bot reads from
and serves to are the app's own, kept in `plugins.json` in its data directory, never HMC's
settings.

| Plugin | Holds | Empty |
|---|---|---|
| Telegram | ops chat, operator (the one sender), dev feed chat | no ops chat or operator: the bot answers nobody; no dev chat: the feed goes to the ops chat |
| Addresses | Prometheus, Home Assistant, Forge, Forge owner | that integration's commands say they are not set up |

Each plugin shows its state as words, never an id. A change is read by the bot on its next
message, no restart: the web container writes the file and the bot sidecar reads it on every
update. A value the bot would not accept (a chat id that is not numeric, an address that is not
http or https) is refused where it is typed.

**Settings** (HMC, the app's settings): `hmc_api`, the address this pod reaches HMC at.

**Secrets** (HMC, the app's secrets):

| Secret | For | Missing |
|---|---|---|
| `HMCHATOPS_TG_TOKEN` | the bot's own BotFather token | bot stays idle |
| `HMCHATOPS_WEBHOOK_SECRET` | the forge webhook (generated) | hook refuses deliveries |
| `HMCHATOPS_HMC_TOKEN` | HMC API token: `apps.read apps.update apps.restart apps.remove host.read host.power agents` | host and app commands off |
| `HMCHATOPS_HA_TOKEN` | Home Assistant long-lived token | `/ha`, `/harestart` off |
| `HMCHATOPS_FORGE_TOKEN` | forge token that reads and writes issues | `/backlog` off |

Never reuse Home Assistant's bot token: two pollers steal each other's updates.

**Telegram**: disable privacy mode in BotFather, or the keyboard's group labels do not arrive in
a group. To find a new group's id, add the bot and read the `SEEN … chat id=` line in its log.

**Forge webhook**: point it at the app's `/hook` with the same secret. To change the secret,
create a new hook and delete the old one: a PATCH can keep signing with the old secret. Test with
the forge's hook test and read the app's log.

## Backup and restore

Back up the `data` directory: `plugins.json` there is the only durable state, and holds the
chat and user ids and the service addresses, no credential. Secrets are in HMC. Restoring the file
restores the bot's chats and addresses; without it a new install starts from HMC's values once.

## Monitoring

- `healthz` for the web container.
- The status page and the Plugins facts list each value and secret as set or not set, and the
  version.
- The bot's log: `getUpdates not ok` with 409 means another poller holds the token.

## Upgrade

HMC updates the image from the App Store.
