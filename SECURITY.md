# Security

## Report a problem

Use GitHub's private form: open the **Security** tab of this repository and choose **Report a
vulnerability**. Do not open a public issue for a security problem.

## Supported version

Only the newest version receives fixes.

## What this app protects

- The bot answers one person in one chat. Both ids are set in HMC, and every other message is ignored.
- Stop, uninstall, update, restart of Home Assistant and reboot need a one-time code from the same person.
- The app has no rights on the host. HMC, Home Assistant and the forge each check what they are asked.
- Logs are cut to a length and cleaned of secrets before they go to Telegram.
- Tokens stay in HMC's store and reach the app as environment values. They are never shown or logged.
- Every web page needs the sign-in token that HMC issues.

## Accepted

- Telegram can read what the bot writes. Bot chats are not end-to-end encrypted.
- Whoever holds the unlocked phone of that one person can use the bot.
