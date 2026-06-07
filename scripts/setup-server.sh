#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python -m playwright install chromium
./.venv/bin/python -c "import cloakbrowser; cloakbrowser.ensure_binary()"

mkdir -p ~/.config/systemd/user
cp deploy/systemd/user/*.service deploy/systemd/user/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload

echo
echo "Server setup complete."
echo
echo "Next:"
echo "  1. Create/edit .env with SLACK_WEBHOOK_URL and optional EMAIL_RECIPIENTS, SMTP_USERNAME, SMTP_PASSWORD."
echo "  2. Create/edit config.local.toml with your market URLs and enabled sources."
echo "  3. Test sources and Slack:"
echo "       ./.venv/bin/python finder.py --list-sources"
echo "       ./.venv/bin/python finder.py --dry-run"
echo "       ./.venv/bin/python scripts/check_slack.py"
echo "       ./.venv/bin/python scripts/check_email.py"
echo "  4. Enable timers:"
echo "       systemctl --user enable --now housing-finder-scrape.timer"
echo "       systemctl --user enable --now housing-finder-digest.timer"
echo "       systemctl --user enable --now housing-finder-email-daily.timer"
echo "       systemctl --user enable --now housing-finder-email-weekly.timer"
echo "       systemctl --user enable --now housing-finder-email-monthly.timer"
echo "  5. Optional interactive Slack bot:"
echo "       systemctl --user enable --now housing-finder-slack-bot.service"
echo
echo "If timers do not run after logout, enable linger from a sudo shell:"
echo "  sudo loginctl enable-linger \"$USER\""
