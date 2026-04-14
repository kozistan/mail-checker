#!/bin/bash
# Mail Checker — one-click setup for macOS
# Installs backend (Python + launchd) and converts extension for Safari
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_SRC="$SCRIPT_DIR/backend"
EXTENSION_SRC="$SCRIPT_DIR/extension"

INSTALL_DIR="/usr/local/lib/mail-checker"
PLIST_NAME="cz.toggle.mail-checker"
PLIST_PATH="$HOME/Library/LaunchAgents/$PLIST_NAME.plist"
APP_DIR="$HOME/Applications/Mail Checker"

echo "=== Mail Checker Setup ==="
echo ""

# --- 1. Install backend ---
echo "[1/5] Installing backend to $INSTALL_DIR..."
sudo mkdir -p "$INSTALL_DIR"
sudo chown "$(whoami)" "$INSTALL_DIR"

# Create config from example if not exists
if [ ! -f "$INSTALL_DIR/config.json" ]; then
    cp "$BACKEND_SRC/config.example.json" "$INSTALL_DIR/config.json"
    chmod 600 "$INSTALL_DIR/config.json"
    echo "  Created config.json from example — edit it or add accounts via the extension settings."
else
    echo "  config.json already exists — keeping it."
fi

cp "$BACKEND_SRC/server.py" "$INSTALL_DIR/"
cp "$BACKEND_SRC/requirements.txt" "$INSTALL_DIR/"

# --- 2. Python venv ---
echo "[2/5] Setting up Python venv..."
if [ ! -d "$INSTALL_DIR/venv" ]; then
    python3 -m venv "$INSTALL_DIR/venv"
fi
"$INSTALL_DIR/venv/bin/pip" install -q -r "$INSTALL_DIR/requirements.txt"
echo "  Done."

# --- 3. Store IMAP passwords in Keychain ---
echo "[3/5] Storing IMAP passwords in macOS Keychain..."
echo "  (For Gmail: use App Passwords — Google Account > Security > App Passwords)"
echo ""

ACCOUNTS=$(python3 -c "
import json
with open('$INSTALL_DIR/config.json') as f:
    for a in json.load(f).get('accounts', []):
        print(f\"{a['key']}|{a['email']}\")
")

if [ -z "$ACCOUNTS" ]; then
    echo "  No accounts in config.json — add them via the extension settings page after install."
else
    while IFS='|' read -r key email_addr; do
        if security find-generic-password -s "mail-checker-$key" -a "$email_addr" >/dev/null 2>&1; then
            echo "  [$key] $email_addr — already in Keychain (skip)"
        else
            echo -n "  [$key] IMAP password for $email_addr: "
            read -rs password
            echo ""
            if [ -n "$password" ]; then
                security add-generic-password -s "mail-checker-$key" -a "$email_addr" -w "$password"
                echo "    Stored in Keychain."
            else
                echo "    Skipped."
            fi
        fi
    done <<< "$ACCOUNTS"
fi
echo ""

# --- 4. Install launchd service ---
echo "[4/5] Installing launchd service (auto-start on login)..."

PYTHON_PATH="$INSTALL_DIR/venv/bin/python3"

cat > "$PLIST_PATH" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$PLIST_NAME</string>
    <key>ProgramArguments</key>
    <array>
        <string>$PYTHON_PATH</string>
        <string>$INSTALL_DIR/server.py</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/tmp/mail-checker.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/mail-checker.err</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"
echo "  Backend running at http://127.0.0.1:5555"
echo "  Logs: /tmp/mail-checker.log"

# --- 5. Build Safari extension ---
echo "[5/5] Building Safari extension..."

mkdir -p "$APP_DIR/extension"
cp -r "$EXTENSION_SRC"/* "$APP_DIR/extension/"

# Check if Xcode project already exists
if [ -d "$APP_DIR/build/MailChk/MailChk.xcodeproj" ]; then
    echo "  Xcode project already exists."
    echo "  Opening Xcode — press Cmd+R to rebuild..."
    open "$APP_DIR/build/MailChk/MailChk.xcodeproj"
else
    echo "  Converting web extension to Safari app..."
    if command -v xcrun >/dev/null 2>&1; then
        xcrun safari-web-extension-converter "$APP_DIR/extension" \
            --project-location "$APP_DIR/build" \
            --app-name "MailChk" \
            --bundle-identifier "cz.toggle.mailchk" \
            --no-open 2>&1 | tail -3

        echo ""
        echo "  Opening Xcode project..."
        open "$APP_DIR/build/MailChk/MailChk.xcodeproj"
    else
        echo "  Xcode not found — install Xcode from the App Store, then re-run this script."
    fi
fi

echo ""
echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. In Xcode: Cmd+R (build & run)"
echo "  2. Safari > Settings > Extensions > enable MailChk"
echo "  3. Click the Mail Checker icon in Safari toolbar"
echo "  4. Add/manage accounts: Safari > Settings > Extensions > MailChk > Preferences"
echo ""
echo "Optional: install terminal-notifier for clickable notifications:"
echo "  brew install terminal-notifier"
echo ""
