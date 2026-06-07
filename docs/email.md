# Email Setup

Email summaries are optional. They use SMTP settings from ignored `.env` or
`config.local.toml`.

## Gmail

For Gmail, create an app password and use it as `SMTP_PASSWORD`. Do not use your
normal account password.

```bash
EMAIL_RECIPIENTS=<recipient-1>,<recipient-2>
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=<smtp-username>
SMTP_PASSWORD=<app-password>
SMTP_FROM=<from-address>
SMTP_USE_TLS=true
```

## Other SMTP Providers

Set the provider host, port, username, password, and TLS flag:

```bash
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=<smtp-user>
SMTP_PASSWORD=<smtp-password>
SMTP_FROM=<from-address>
SMTP_USE_TLS=true
```

## Validate Without Sending

Validate local settings:

```bash
./.venv/bin/python scripts/check_email.py
```

Check SMTP login without sending email:

```bash
./.venv/bin/python scripts/check_email.py --smtp-login
```

Send an explicit test email only when you intend to:

```bash
./.venv/bin/python scripts/check_email.py --send-test
```

## Run Email Digests

Email commands do not post to Slack:

```bash
./.venv/bin/python finder.py --email-daily
./.venv/bin/python finder.py --email-weekly
./.venv/bin/python finder.py --email-monthly
```
