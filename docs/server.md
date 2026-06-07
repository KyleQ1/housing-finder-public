# Server Deployment

These notes describe a generic Linux deployment using user-level `systemd`
timers. The included units assume the repo lives at `~/housing-finder`.

## First Deploy

```bash
cd ~
git clone <repo-url> housing-finder
cd ~/housing-finder
./scripts/setup-server.sh
cp .env.example .env
cp config.toml config.local.toml
```

Edit `.env` for Slack/email secrets and `config.local.toml` for your market
URLs, location keywords, and private source settings.

Run a safe check:

```bash
./.venv/bin/python finder.py --dry-run
./.venv/bin/python scripts/check_slack.py
./.venv/bin/python scripts/check_email.py
```

Seed existing matches if you do not want the first live run to post the current
backlog:

```bash
./.venv/bin/python finder.py --seed
```

Enable scheduled runs:

```bash
systemctl --user enable --now housing-finder-scrape.timer
systemctl --user enable --now housing-finder-digest.timer
systemctl --user enable --now housing-finder-email-daily.timer
systemctl --user enable --now housing-finder-email-weekly.timer
systemctl --user enable --now housing-finder-email-monthly.timer
```

Enable the optional Slack picker bot:

```bash
systemctl --user enable --now housing-finder-slack-bot.service
```

If user timers do not continue running after logout:

```bash
sudo loginctl enable-linger "$USER"
```

## Operations

Check timers:

```bash
systemctl --user list-timers 'housing-finder*'
```

Run jobs manually:

```bash
systemctl --user start housing-finder-scrape.service
systemctl --user start housing-finder-digest.service
```

Read logs:

```bash
journalctl --user -u housing-finder-scrape.service -n 100 --no-pager
journalctl --user -u housing-finder-digest.service -n 100 --no-pager
journalctl --user -u housing-finder-email-daily.service -n 100 --no-pager
journalctl --user -u housing-finder-email-weekly.service -n 100 --no-pager
journalctl --user -u housing-finder-slack-bot.service -n 100 --no-pager
```

Update code:

```bash
cd ~/housing-finder
git pull
./.venv/bin/pip install -r requirements.txt
systemctl --user daemon-reload
systemctl --user restart housing-finder-slack-bot.service
```

## Backups

Back up private runtime state separately from the public repo:

- `.env`
- `config.local.toml`
- `.secrets/`
- `store.sqlite`

`store.sqlite` prevents repeated alerts and powers weekly/monthly emails.
