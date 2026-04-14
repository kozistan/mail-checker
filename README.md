# Mail Checker

Minimalist multi-account email checker for Safari on macOS. Lightweight Python backend polls IMAP, Safari extension shows unread count in toolbar badge with popup for quick preview and delete.

![macOS](https://img.shields.io/badge/macOS-14%2B-blue) ![Python](https://img.shields.io/badge/Python-3.9%2B-green) ![License](https://img.shields.io/badge/License-MIT-yellow)

## Features

- **Multi-account** — Gmail, Outlook, any IMAP server
- **Toolbar badge** — live unread count on the Safari toolbar icon
- **Popup** — preview sender, subject, snippet; click to open webmail; swipe to delete
- **Notifications** — macOS notifications on new mail, click to open webmail
- **Settings page** — add/remove/edit accounts from Safari preferences (no terminal needed)
- **Secure** — passwords in macOS Keychain, bearer token auth, CORS locked to localhost
- **Dark mode** — follows system appearance

## Requirements

- macOS 14+ with Safari 17+
- Python 3.9+
- Xcode (for building the Safari extension)

## Install

```bash
git clone https://github.com/kozistan/mail-checker.git
cd mail-checker
./setup.sh
```

The setup script will:

1. Install the Python backend to `/usr/local/lib/mail-checker/`
2. Create a Python venv and install dependencies (FastAPI + Uvicorn)
3. Prompt for IMAP passwords and store them in macOS Keychain
4. Install a launchd service (auto-starts on login)
5. Convert the web extension to a Safari app via Xcode

After setup:

1. In Xcode: **Cmd+R** (build & run)
2. **Safari > Settings > Extensions > enable MailChk**
3. Click the envelope icon in Safari toolbar

## Add accounts

**Option A: Settings page (recommended)**

Safari > Settings > Extensions > MailChk > Preferences

**Option B: Edit config + Keychain manually**

```bash
# Edit config
nano /usr/local/lib/mail-checker/config.json

# Store password in Keychain (use single quotes for passwords with $ signs)
security add-generic-password -s "mail-checker-my-gmail" -a "me@gmail.com" -w 'APP_PASSWORD'

# Restart backend
launchctl unload ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
launchctl load ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
```

### Gmail

Gmail requires an **App Password** (not your regular password):

1. Go to [Google Account > Security > App Passwords](https://myaccount.google.com/apppasswords)
2. Create a new app password for "Mail"
3. Use that 16-character password in the setup

### Config format

```json
{
  "poll_interval": 300,
  "port": 5555,
  "accounts": [
    {
      "key": "my-gmail",
      "email": "you@gmail.com",
      "imap_server": "imap.gmail.com",
      "webmail": "https://mail.google.com/mail/u/?authuser=you@gmail.com"
    },
    {
      "key": "work-outlook",
      "email": "you@company.com",
      "imap_server": "outlook.office365.com",
      "webmail": "https://outlook.office365.com/mail/"
    }
  ]
}
```

## Architecture

```
Mac (localhost)
├── Python backend (127.0.0.1:5555)
│   ├── IMAP polling (configurable interval)
│   ├── macOS Keychain for passwords
│   ├── Bearer token auth (random, per-session)
│   └── macOS notifications via terminal-notifier
└── Safari Extension (MailChk)
    ├── background.js  — browser.alarms polling, badge updates
    ├── popup          — email list, delete, click-to-webmail
    └── options        — account management UI
```

### Security

- **Passwords** never leave the backend — stored in macOS Keychain, used server-side for IMAP
- **Bearer token** generated at each backend start, stored in `~/.config/mail-checker/auth-token` (chmod 600)
- **CORS** restricted to `safari-web-extension://` and `127.0.0.1` origins
- **No raw errors** exposed to clients
- **URL validation** in the extension — only `http://` and `https://` allowed

## Clickable notifications

By default, notifications use `osascript` (not clickable). Install `terminal-notifier` for click-to-open-webmail:

```bash
brew install terminal-notifier
```

Then restart the backend:

```bash
launchctl unload ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
launchctl load ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
```

## Troubleshooting

```bash
# Check if backend is running
launchctl list | grep mail-checker

# View logs
tail -f /tmp/mail-checker.log    # access log
tail -f /tmp/mail-checker.err    # errors

# Test API
TOKEN=$(cat ~/.config/mail-checker/auth-token)
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:5555/status | python3 -m json.tool

# Force refresh
curl -s -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1:5555/refresh

# Restart backend
launchctl unload ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
launchctl load ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
```

## Uninstall

```bash
# Stop and remove backend
launchctl unload ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
rm ~/Library/LaunchAgents/cz.toggle.mail-checker.plist
sudo rm -rf /usr/local/lib/mail-checker
rm -rf ~/.config/mail-checker

# Remove extension
rm -rf ~/Applications/Mail\ Checker

# Remove Keychain passwords (for each account)
security delete-generic-password -s "mail-checker-my-gmail"
```

## License

MIT
