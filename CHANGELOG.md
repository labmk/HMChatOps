# Changes

## No dev feed (2.05.0)

- The forge's feed in Telegram is gone, with its webhook address, the dev feed chat in Plugins
  and the secret `HMCHATOPS_WEBHOOK_SECRET`. Repository activity is followed in GitHub's own app.

## No backlog command (2.04.0)

- `/backlog` is gone, with its button, the Forge address and owner in Plugins, and the secret
  `HMCHATOPS_FORGE_TOKEN`. Issues are read and written on GitHub.

## Documentation (2.03.7)

- Distinguish Telegram administration commands from developer tools.

## The tests use an invented forge account (2.03.6)

- The backlog tests no longer name a real account. The app itself is unchanged.

## What others can do (2.03.5)

- `CONTRIBUTING.md` says what anyone can do with the project and how a change gets in.

## Neutral documentation (2.03.4)

- The documentation says in neutral words what the app is and does.

## The AI declaration (2.03.3)

- `AI-DECLARATION.md` says what a human does and what AI does: requirements, development, testing.

## Licence and third-party notices (2.03.2)

- MIT licence, a security policy and contributing notes are added.
- `THIRD-PARTY.md` lists every package, program, font, model and data set of others, with its licence; the image carries it.

## The old plugin settings are gone (2.03.1)

- HMC's settings no longer show the seven "moved to Plugins" entries; only the pod's address of HMC is left.
- A form under Plugins saves at once, also before HMC has answered the app's first question.
- **Operator:** an install older than 2.03.0 updates to 2.03.0 first, or enters the values again under Plugins.

## Plugins in the app's menu (2.03.0)

- Contract 2.12: HMC's page of HMChatOps has a Plugins card, Telegram and Addresses, drawn from the app's own menu.
- Telegram holds the ops chat, the operator and the dev feed chat; Addresses holds Prometheus, Home Assistant, the forge and its owner. Each has state facts and a form; an id or address the bot would not accept is refused where it is typed.
- The values are the app's own, in `plugins.json` in the data volume; the bot reads them on every update, so a change needs no restart.
- The first copy from HMC is read into Plugins once, so the bot keeps the same values across the switch. The old settings stay declared, labelled "moved to Plugins", and go in the next release.
- hmkit pinned at 7.31.0.

## The bot wears the app's icon (2.02.0)

- The Telegram bot's profile photo is HMChatOps' icon.
- Set when the bot starts on a token, once per token and photo.

## Documentation in the shared structure (2.01.2)

- README, user, architecture, operations, development and agent files written from the code.
- Build plan, test scope note and changelog of majors 1 and 0 moved to `the archive`.
- `/diff`, `/deploy` and the hand-unit refusal no longer point at the removed host `hmctl`.

## Finished plans retired (2.01.1)

- Finished plans moved to the `the archive` repo; routing lines no longer cite them.

## Contract 2.2: settings are placed (2.01.0)

Operator 2026-12-07 (hmkit blocks/ui.md, HMC docs/app-menu-plan.md): HMC sorts an app's nodes into its
Secrets and plugins, Status and Observability sections by `place`, not by code per app.

- Declares contract 2.2; vendors hmkit 7.03.0 at 7dd3699 (spec, schemas, tools, hm-bar, hmstate).
- Settings `tg_chat`, `tg_user`, `tg_dev_chat`, `prometheus`, `ha_api`, `forge_api`, `forge_owner` carry
  `place: "plugins"`: they are what the bot reads from and serves to. `hmc_api` stays in App specifics
  (how the pod reaches HMC, not a source).
- No menu nodes, so no `status` or `observability` place; no web UI change, so no account menu.

## Contract 2.0 (2.00.0)

hmkit 7.00.0 (HMC#527, hmkit docs/contract-2.0-plan.md step 2): HMC speaks one contract major,
and 2.0 removes the 1.x settings push and the one-time `app/import`.

- Declares contract 2.0; vendors hmkit 7.00.0 at 145e7ec.
- The 1.x `settings` table hand-over and its read-only fallback are gone.
- Runs only against an HMC on 2.0: a 1.x HMC refuses it at enrol.

