# Using HMChatOps

## Open the menu

In the ops chat, send `/start` or `/menu`. The keyboard shows the groups: OS, Mon&Diag, Pods,
Agents, HA. Pick a group, then a command. `◀ Main Menu` goes back. `/help` lists every command
and the apps HMC knows.

Only the configured person in the configured chat is answered. Anyone else in the chat gets
"not authorised". The chat, the person and the dev feed chat are set in HMC's page of HMChatOps,
Plugins, Telegram.

## Check the house

| Command | Answers |
|---|---|
| `/status` | uptime, load, memory, disk, anything scheduled |
| `/disk` | filesystems, image stores, largest apps, last cleanup |
| `/pods` | each app: owner, state, containers up, restarts; flags a restart loop |
| `/logs <app> [n]` | the last lines of an app (40 by default, 200 at most), secrets blanked |
| `/probes` | how many probes are up, and which are down |
| `/alerts` | firing alerts |
| `/updates` | pending OS packages, and per app: update, hold, floating or current |

## Act on an app

- `/restart <app>` runs at once.
- `/stop <app>`, `/uninstall <app> [keep|aside]` and `/updatepods <app> <tag>` reply with a
  code. Send `/confirm <code>` within 60 seconds to run it.
- Uninstall never deletes data: `keep` (default) leaves it, `aside` moves it out of the way.
- `/updatepods <app>` without a tag lists the running tag and the available ones.
- Without an app name, these commands offer a button per app.
- An app HMC does not own (the proxy, CI, HMC itself) is refused: act on it on the host.

## Reboot the host

`/reboot` asks for a code; once confirmed the host reboots after a short delay and the reply
lists the agent sessions that will end. `/reboot cancel` stops it, no code needed. The bot comes
back by itself.

## Home Assistant

- `/ha check` checks the configuration.
- `/ha state <entity_id>` shows an entity's state and attributes.
- `/ha reload <domain>` checks first and reloads only a valid configuration; without a domain it
  offers buttons.
- `/harestart` restarts Home Assistant, with a code.

Device control is not here: it belongs to Home Assistant's own assistant.

## Agent sessions

`/claude` and `/codex` take `session [name]`, `list` and `stop <name>|all`. `stop` without a name
shows the list and a button per session. The Agents group shows only the providers the host
offers.

## Backlog

- `/backlog list [repo ...]`: open issues per repository.
- `/backlog add <repo> "<title>" --verify CMD [--body TEXT]`: an issue with the command that
  closes it.
- `/backlog reject <repo> "<title>" --reason WHY`: a closed, rejected issue.
- `/backlog close <repo>#<n> [reason]`.

## Dev feed

The dev chat gets one line per forge event, delivered silently. The bot ignores commands there.
Without a dev chat the lines go to the ops chat.

## Set it up

In HMC, open HMChatOps and its Plugins.

- **Telegram**: its facts say whether the bot is polling and which of the ops chat, the operator
  and the dev chat are set. The form holds the three ids. The bot uses a saved change from its
  next message.
- **Addresses**: facts for Prometheus, Home Assistant and the forge, with whether each token is
  set; the form holds the addresses and the forge owner whose repositories `/backlog` lists.

A command whose address is empty says it is not set up. The tokens are set in HMC's Secrets.

## `/diff` and `/deploy`

They answer where to run them: they are a host tool, out of the bot's reach.
