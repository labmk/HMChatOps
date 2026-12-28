# HMChatOps

HMChatOps controls the home server from a Telegram chat. It answers commands from one person in one chat:
host status, apps, logs, updates, Home Assistant checks, the backlog and agent sessions. A
second chat gets a feed of what happens on the forge, without sound.

It is for a household that runs HMC. It has no host access of its own: everything it changes
goes through HMC, Home Assistant or the forge, with their own permissions.

## What you get

- **A menu keyboard**: groups for the host, monitoring, apps, agents and Home Assistant; a
  command that needs an app or a session offers buttons to pick it.
- **Read at once**: status, disk, apps, logs, probes, alerts, pending updates, HA config check.
- **Reversible at once**: restart an app, start or stop an agent session.
- **Confirmed**: stop, uninstall, update, Home Assistant restart and host reboot each ask for a
  one-time code from the same person within a minute. A reboot can be cancelled without one.
- **Backlog from the chat**: list, add, reject and close forge issues.
- **Dev feed**: one silent line per push, pull request, issue, comment, release and branch.
- **Nothing secret leaves**: logs are capped and scrubbed before they reach Telegram.
- Each integration is optional: a missing one disables only its commands, and says so.

## Install

HMC installs it from its App Store. Then, in HMC, give it its own BotFather token and an HMC API
token; the chat and user ids and the service addresses are set in the app's own Plugins in HMC
(see [operations](docs/operations.md)).

## Documentation

- [How to use it](docs/user.md)
- [How it is built](docs/architecture.md)
- [Running it](docs/operations.md)
- [Development](docs/development.md)
- [Changes](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md), [Security](SECURITY.md)

## Licence

MIT, see [LICENSE](LICENSE). Others' work: [third-party notices](THIRD-PARTY.md).

Made with AI, directed by a human: [AI declaration](AI-DECLARATION.md).
