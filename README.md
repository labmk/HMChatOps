# HMChatOps

**Monitor and manage your home server from Telegram.**

Check disk usage, inspect application logs and review available updates from one authorised
chat. HMChatOps accepts commands from one configured user in that chat. It uses the permissions
of the connected services and has no direct host access.

## Server administration

- Check host status, alerts, app health and Home Assistant configuration. Log excerpts are limited and filtered.
- Restart an app directly. Stopping, uninstalling or updating an app, restarting Home Assistant
  and rebooting the host require a one-time code from the same user within a minute.
- Cancel a pending reboot without a code.

## Development tools

Manage issues, start or stop agent sessions and follow pushes, reviews and releases in a
separate silent feed. Each integration is optional. Commands explain which service is missing.

## Install

Install HMChatOps from the [HMC](https://github.com/labmk/HMC) **App Store**. Then, in HMC, give it its own BotFather token and an HMC API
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
