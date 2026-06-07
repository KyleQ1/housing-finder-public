# Slack Setup

Slack has two modes in this project:

- Incoming webhook: posts alerts and digests.
- Socket Mode bot: optional interactive picker with per-user preferences.

The webhook is enough for scheduled alerts. Add bot tokens only if you want the
interactive picker.

## Create The App

1. Go to `https://api.slack.com/apps`.
2. Create a new app from a manifest.
3. Paste `slack-app-manifest.yaml`.
4. Install the app to the workspace.
5. Copy the incoming webhook URL for the channel that should receive alerts.

Put the webhook in ignored `.env`:

```bash
SLACK_WEBHOOK_URL=<slack-webhook-url>
```

Validate the local webhook setting without sending a message:

```bash
./.venv/bin/python scripts/check_slack.py --webhook
```

Slack webhooks cannot be fully proven without posting to the channel. To send an
explicit webhook test message later, run:

```bash
./.venv/bin/python scripts/check_slack.py --webhook --send-test
```

## Interactive Picker

In the Slack app settings:

1. Enable Socket Mode.
2. Create an app-level token with `connections:write`.
3. Copy the bot token and app token.
4. Invite the bot user to the target channel.

Add to `.env`:

```bash
SLACK_BOT_TOKEN=<slack-bot-token>
SLACK_APP_TOKEN=<slack-app-token>
SLACK_PICKER_CHANNEL=housing-finder
SLACK_PICKER_CHANNEL_ID=
SLACK_PICKER_AUTO_POST=true
```

If you know the channel ID, set `SLACK_PICKER_CHANNEL_ID`; it is more reliable
than lookup by name.

Post one picker:

```bash
./.venv/bin/python slack_bot.py --post-picker
```

Run the long-lived bot:

```bash
./.venv/bin/python slack_bot.py
```

Validate bot tokens and channel lookup without posting:

```bash
./.venv/bin/python scripts/check_slack.py --bot --api
```

Send an explicit bot test message only when you intend to:

```bash
./.venv/bin/python scripts/check_slack.py --bot --send-test
```

## Market Picker Labels

The picker location labels come from config:

```toml
[search.picker_locations.primary]
label = "Main search"
keywords = ["your city", "your neighborhood"]

[search.picker_locations.nearby]
label = "Nearby"
keywords = ["nearby city"]
```

When users click Post matches, those keywords are applied to recently observed
inventory in `store.sqlite`.
