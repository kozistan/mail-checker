#!/usr/bin/env python3
"""Mail Checker Backend — IMAP polling + REST API for Safari extension.

Security model:
  - Bearer token auth on all endpoints (random token generated at startup)
  - Token stored in ~/.config/mail-checker/auth-token (chmod 600)
  - CORS restricted to localhost origins only
  - No raw exception strings exposed to clients
  - Safe notifications (no shell injection)
"""

from __future__ import annotations

import imaplib
import email
import email.header
import json
import os
import quopri
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from email.utils import parsedate_to_datetime
from typing import Optional

from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# --- Auth token management ---

TOKEN_DIR = Path.home() / ".config" / "mail-checker"
TOKEN_FILE = TOKEN_DIR / "auth-token"


def generate_auth_token() -> str:
    """Generate random bearer token, store in file with restricted perms."""
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(48)
    TOKEN_FILE.write_text(token)
    os.chmod(TOKEN_FILE, 0o600)
    return token


AUTH_TOKEN = generate_auth_token()

CONFIG_PATH = Path(__file__).parent / "config.json"

# --- In-memory state ---

cache = {
    "emails": [],
    "accounts": {},
    "last_check": None,
}
cache_lock = threading.Lock()
polling_active = threading.Event()


# --- Auth dependency ---

def verify_token(request: Request):
    """Verify Bearer token on every request."""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer ") or auth[7:] != AUTH_TOKEN:
        raise HTTPException(status_code=401, detail="Unauthorized")


# --- App setup ---

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start background polling on app startup."""
    t = threading.Thread(target=poll_loop, daemon=True)
    t.start()
    yield


app = FastAPI(title="Mail Checker", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1", "http://localhost"],
    allow_origin_regex=r"^(safari-web-extension://.*|http://127\.0\.0\.1(:\d+)?|http://localhost(:\d+)?)$",
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# --- Config helpers ---

def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return json.load(f)


def save_config(config: dict):
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    os.chmod(CONFIG_PATH, 0o600)


# --- Keychain helpers ---

def get_password(key: str) -> str:
    """Read password from macOS Keychain."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", f"mail-checker-{key}", "-w"],
            capture_output=True, text=True, timeout=5,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    except Exception:
        return ""


def set_password(key: str, email_addr: str, password: str) -> bool:
    """Store password in macOS Keychain."""
    try:
        subprocess.run(
            ["security", "delete-generic-password", "-s", f"mail-checker-{key}"],
            capture_output=True, timeout=5,
        )
        result = subprocess.run(
            ["security", "add-generic-password",
             "-s", f"mail-checker-{key}", "-a", email_addr, "-w", password],
            capture_output=True, timeout=5,
        )
        return result.returncode == 0
    except Exception:
        return False


def delete_password(key: str) -> bool:
    """Delete password from macOS Keychain."""
    try:
        result = subprocess.run(
            ["security", "delete-generic-password", "-s", f"mail-checker-{key}"],
            capture_output=True, timeout=5,
        )
        return result.returncode == 0
    except Exception:
        return False


# --- IMAP helpers ---

@contextmanager
def imap_connection(server: str, email_addr: str, password: str, readonly: bool = True):
    """Context manager for safe IMAP connections with auto-logout."""
    imap = imaplib.IMAP4_SSL(server, 993)
    try:
        imap.login(email_addr, password)
        imap.select("INBOX", readonly=readonly)
        yield imap
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def decode_header_value(raw: str) -> str:
    """Decode RFC 2047 encoded header."""
    if not raw:
        return ""
    parts = email.header.decode_header(raw)
    decoded = []
    for part, charset in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(part)
    return " ".join(decoded)


def parse_from(raw: str) -> tuple[str, str]:
    """Parse From header into (name, email)."""
    m = re.match(r'"?(.+?)"?\s*<(.+?)>', raw)
    if m:
        return m.group(1).strip('" '), m.group(2)
    return raw, raw


def extract_snippet_from_bytes(raw_bytes: bytes) -> str:
    """Extract text snippet from partial body bytes, decode QP/HTML."""
    if not raw_bytes:
        return ""
    text = raw_bytes.decode("utf-8", errors="replace")
    text = re.sub(r"^--.+$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^Content-\S+:.*$", "", text, flags=re.MULTILINE)
    try:
        text = quopri.decodestring(text.encode("utf-8", errors="replace")).decode("utf-8", errors="replace")
    except Exception:
        pass
    text = re.sub(r"<[^>]*>?", " ", text)
    text = re.sub(r"&\w+;", " ", text)
    text = re.sub(r"&#\d+;", " ", text)
    text = re.sub(r"<[?!][^>]*>?", " ", text)
    text = re.sub(r"[<>]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text or text.startswith("?xml") or text.startswith("!DOCTYPE"):
        return ""
    return text[:150]


def check_account(account: dict) -> list[dict]:
    """Check one IMAP account, return list of unread emails."""
    password = get_password(account["key"])
    if not password:
        raise ValueError(f"No password in Keychain for {account['key']}")

    with imap_connection(account["imap_server"], account["email"], password) as imap:
        _, data = imap.search(None, "UNSEEN")
        nums = data[0].split()
        if not nums:
            return []

        nums = nums[-25:]
        emails = []
        for num in nums:
            try:
                _, msg_data = imap.fetch(
                    num, "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")

                uid = ""
                raw_headers = b""
                for part in msg_data:
                    if isinstance(part, tuple):
                        uid_match = re.search(rb"UID (\d+)", part[0])
                        if uid_match:
                            uid = uid_match.group(1).decode()
                        if len(part) > 1 and isinstance(part[1], bytes):
                            raw_headers = part[1]
                        break

                if not raw_headers:
                    continue

                snippet = ""
                try:
                    _, body_data = imap.fetch(num, "(BODY.PEEK[TEXT]<0.512>)")
                    for part in body_data:
                        if isinstance(part, tuple) and len(part) > 1:
                            snippet = extract_snippet_from_bytes(part[1])
                            break
                except Exception:
                    pass

                headers_str = raw_headers.decode("utf-8", errors="replace")
                from_raw = ""
                subject = "(no subject)"
                date_iso = ""

                for line in re.split(r"\r?\n(?!\s)", headers_str):
                    line = line.strip()
                    lower = line.lower()
                    if lower.startswith("from:"):
                        from_raw = decode_header_value(line[5:].strip())
                    elif lower.startswith("subject:"):
                        subject = decode_header_value(line[8:].strip()) or "(no subject)"
                    elif lower.startswith("date:"):
                        try:
                            date_dt = parsedate_to_datetime(line[5:].strip())
                            date_iso = date_dt.astimezone(timezone.utc).isoformat()
                        except Exception:
                            date_iso = line[5:].strip()

                from_name, from_email_addr = parse_from(from_raw)
                emails.append({
                    "account": account["key"],
                    "account_email": account["email"],
                    "uid": uid,
                    "from_name": from_name,
                    "from_email": from_email_addr,
                    "subject": subject,
                    "snippet": snippet,
                    "date": date_iso,
                    "webmail": account.get("webmail", ""),
                })
            except Exception:
                continue

        return emails


# --- Notifications ---

def _find_terminal_notifier() -> str | None:
    """Find terminal-notifier binary."""
    path = shutil.which("terminal-notifier")
    if path:
        return path
    for p in ["/opt/homebrew/bin/terminal-notifier", "/usr/local/bin/terminal-notifier"]:
        if os.path.isfile(p):
            return p
    return None


TERMINAL_NOTIFIER = _find_terminal_notifier()


def send_notification(title: str, subtitle: str, body: str, open_url: str = ""):
    """Send macOS notification. Uses terminal-notifier (clickable) with osascript fallback."""
    if TERMINAL_NOTIFIER:
        cmd = [
            TERMINAL_NOTIFIER,
            "-title", title[:200],
            "-subtitle", subtitle[:200],
            "-message", body[:200],
            "-sound", "Glass",
            "-group", "mail-checker",
        ]
        if open_url:
            cmd.extend(["-open", open_url])
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except Exception:
            pass

    # Fallback: osascript (not clickable)
    def sanitize(s: str) -> str:
        return re.sub(r'["\\\x00-\x1f]', '', s)[:200]
    script = f'display notification "{sanitize(body)}" with title "{sanitize(title)}" subtitle "{sanitize(subtitle)}" sound name "Glass"'
    try:
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


# --- Polling ---

def poll_all():
    """Poll all accounts and update cache."""
    if polling_active.is_set():
        return
    polling_active.set()

    try:
        config = load_config()
        all_emails = []
        account_stats = {}
        threads = []
        results = {}
        errors = {}

        def worker(acc):
            try:
                results[acc["key"]] = check_account(acc)
            except Exception as e:
                results[acc["key"]] = []
                errors[acc["key"]] = str(e)

        for acc in config.get("accounts", []):
            t = threading.Thread(target=worker, args=(acc,))
            threads.append(t)
            t.start()

        for t in threads:
            t.join(timeout=30)

        for acc in config.get("accounts", []):
            key = acc["key"]
            mails = results.get(key, [])
            all_emails.extend(mails)
            account_stats[key] = {
                "email": acc["email"],
                "unread": len(mails),
                "error": key in errors,
            }

        all_emails.sort(key=lambda x: x.get("date", ""), reverse=True)

        with cache_lock:
            old_keys = {(e["account"], e.get("uid", "")) for e in cache["emails"]}
            new_emails = [e for e in all_emails
                          if (e["account"], e.get("uid", "")) not in old_keys and e.get("uid")]

            for em in new_emails:
                send_notification(
                    title="Mail Checker",
                    subtitle=em["account_email"],
                    body=f'{em["from_name"]}: {em["subject"]}',
                    open_url=em.get("webmail", ""),
                )

            cache["emails"] = all_emails
            cache["accounts"] = account_stats
            cache["last_check"] = datetime.now(timezone.utc).isoformat()
    finally:
        polling_active.clear()


def poll_loop():
    """Background polling loop."""
    config = load_config()
    interval = config.get("poll_interval", 300)
    while True:
        try:
            poll_all()
        except Exception as e:
            print(f"[poll] error: {e}", file=sys.stderr)
        time.sleep(interval)


# --- API endpoints ---

@app.get("/auth-token")
def get_auth_token():
    """Return auth token (localhost-only bootstrap)."""
    return {"token": AUTH_TOKEN}


@app.get("/status", dependencies=[Depends(verify_token)])
def get_status():
    """Combined endpoint: emails + accounts + last_check."""
    with cache_lock:
        return {
            "emails": cache["emails"],
            "accounts": cache["accounts"],
            "total_unread": len(cache["emails"]),
            "last_check": cache["last_check"],
            "polling": polling_active.is_set(),
        }


@app.get("/emails", dependencies=[Depends(verify_token)])
def get_emails(account: Optional[str] = None):
    with cache_lock:
        emails = cache["emails"]
        if account:
            emails = [e for e in emails if e["account"] == account]
        return {
            "emails": emails,
            "total_unread": len(cache["emails"]),
            "last_check": cache["last_check"],
        }


@app.get("/accounts", dependencies=[Depends(verify_token)])
def get_accounts():
    with cache_lock:
        return {"accounts": cache["accounts"], "last_check": cache["last_check"]}


@app.post("/refresh", dependencies=[Depends(verify_token)])
def refresh():
    """Force immediate poll (synchronous)."""
    if polling_active.is_set():
        return {"status": "already_polling"}
    poll_all()
    with cache_lock:
        return {
            "status": "done",
            "total_unread": len(cache["emails"]),
            "last_check": cache["last_check"],
        }


@app.delete("/email/{account_key}/{uid}", dependencies=[Depends(verify_token)])
def delete_email(account_key: str, uid: str):
    config = load_config()
    account = next((a for a in config.get("accounts", []) if a["key"] == account_key), None)
    if not account:
        return JSONResponse(status_code=404, content={"error": "Account not found"})
    password = get_password(account_key)
    if not password:
        return JSONResponse(status_code=500, content={"error": "Keychain error"})
    try:
        with imap_connection(account["imap_server"], account["email"], password, readonly=False) as imap:
            imap.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
            imap.expunge()
        with cache_lock:
            cache["emails"] = [e for e in cache["emails"]
                               if not (e["account"] == account_key and e.get("uid") == uid)]
            if account_key in cache["accounts"]:
                cache["accounts"][account_key]["unread"] = max(
                    0, cache["accounts"][account_key]["unread"] - 1)
        return {"status": "deleted"}
    except Exception:
        return JSONResponse(status_code=500, content={"error": "IMAP operation failed"})


# --- Account management API ---

@app.get("/config/accounts", dependencies=[Depends(verify_token)])
def list_config_accounts():
    config = load_config()
    accounts = [{
        "key": a["key"], "email": a["email"],
        "imap_server": a["imap_server"], "webmail": a.get("webmail", ""),
        "has_password": bool(get_password(a["key"])),
    } for a in config.get("accounts", [])]
    return {"accounts": accounts, "poll_interval": config.get("poll_interval", 300)}


@app.post("/config/accounts", dependencies=[Depends(verify_token)])
def add_account(body: dict):
    for field in ["key", "email", "imap_server", "password"]:
        if not body.get(field):
            return JSONResponse(status_code=400, content={"error": f"Missing: {field}"})
    key = re.sub(r"[^a-z0-9_-]", "", body["key"].lower())
    if not key:
        return JSONResponse(status_code=400, content={"error": "Invalid key"})
    config = load_config()
    if any(a["key"] == key for a in config.get("accounts", [])):
        return JSONResponse(status_code=409, content={"error": "Key already exists"})
    try:
        with imap_connection(body["imap_server"], body["email"], body["password"]):
            pass
    except Exception:
        return JSONResponse(status_code=400, content={"error": "IMAP connection failed"})
    if not set_password(key, body["email"], body["password"]):
        return JSONResponse(status_code=500, content={"error": "Keychain error"})
    config.setdefault("accounts", []).append({
        "key": key, "email": body["email"],
        "imap_server": body["imap_server"], "webmail": body.get("webmail", ""),
    })
    save_config(config)
    return {"status": "added", "key": key}


@app.put("/config/accounts/{key}", dependencies=[Depends(verify_token)])
def update_account(key: str, body: dict):
    config = load_config()
    account = next((a for a in config.get("accounts", []) if a["key"] == key), None)
    if not account:
        return JSONResponse(status_code=404, content={"error": "Not found"})
    for field in ["email", "imap_server", "webmail"]:
        if field in body:
            account[field] = body[field]
    if body.get("password"):
        try:
            with imap_connection(
                body.get("imap_server", account["imap_server"]),
                body.get("email", account["email"]), body["password"]):
                pass
        except Exception:
            return JSONResponse(status_code=400, content={"error": "IMAP failed with new credentials"})
        if not set_password(key, account["email"], body["password"]):
            return JSONResponse(status_code=500, content={"error": "Keychain error"})
    save_config(config)
    return {"status": "updated"}


@app.delete("/config/accounts/{key}", dependencies=[Depends(verify_token)])
def remove_account(key: str):
    config = load_config()
    before = len(config.get("accounts", []))
    config["accounts"] = [a for a in config.get("accounts", []) if a["key"] != key]
    if len(config["accounts"]) == before:
        return JSONResponse(status_code=404, content={"error": "Not found"})
    delete_password(key)
    save_config(config)
    with cache_lock:
        cache["emails"] = [e for e in cache["emails"] if e["account"] != key]
        cache["accounts"].pop(key, None)
    return {"status": "removed"}


@app.put("/config/poll-interval", dependencies=[Depends(verify_token)])
def set_poll_interval(body: dict):
    interval = max(60, min(3600, int(body.get("interval", 300))))
    config = load_config()
    config["poll_interval"] = interval
    save_config(config)
    return {"status": "updated", "interval": interval}


if __name__ == "__main__":
    import uvicorn
    config = load_config()
    print(f"[mail-checker] Auth token: {TOKEN_FILE}")
    uvicorn.run(app, host="127.0.0.1", port=config.get("port", 5555))
