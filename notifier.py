#!/usr/bin/env python3
"""Announce newly rated Geometry Dash levels to a Discord webhook."""

import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API_URL = "https://gdbrowser.com/api/search/*"
SEEN_FILE = Path(__file__).with_name("seen.txt")
TIMEOUT = 20
ATTEMPTS = 3

# tier name -> embed color
TIERS = {
    "Star Rate": 0xF1C40F,
    "Featured": 0x3498DB,
    "Epic": 0xE67E22,
    "Legendary": 0x9B59B6,
    "Mythic": 0xE91E63,
}


def log(message, level=None):
    """Print a line; 'warning' and 'error' show up as GitHub annotations."""
    print(f"::{level}::{message}" if level else message, flush=True)


def to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def fetch_response():
    """Return GDBrowser's list of awarded levels, or None if unavailable."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = requests.get(API_URL, params={"type": "awarded", "page": 0},
                             headers={"User-Agent": "gd-rate-notifier"},
                             timeout=TIMEOUT)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, list) and data:
                    return data
            log(f"Attempt {attempt}: HTTP {r.status_code}, body {r.text[:80]!r}")
        except (requests.RequestException, ValueError) as exc:
            log(f"Attempt {attempt}: {type(exc).__name__}")
        if attempt < ATTEMPTS:
            time.sleep(5 * attempt)
    return None


def parse_levels(data):
    """Turn GDBrowser results into level dicts, newest first."""
    levels = []
    for item in data:
        if not isinstance(item, dict) or not str(item.get("id", "")).isdigit():
            continue
        song = item.get("songName") or "Unknown"
        if item.get("songAuthor"):
            song += f" by {item['songAuthor']}"
        tier = next((name for name in ("Mythic", "Legendary", "Epic", "Featured")
                     if item.get(name.lower())), "Star Rate")
        levels.append({
            "id": str(item["id"]),
            "name": str(item.get("name") or "Unnamed"),
            "creator": str(item.get("author") or "Unknown"),
            "stars": to_int(item.get("stars")),
            "platformer": bool(item.get("platformer")),
            "difficulty": str(item.get("difficulty") or "N/A"),
            "tier": tier,
            "song": song,
        })
    return levels


def escape(text):
    for char in "\\*_~`|>[]":
        text = text.replace(char, "\\" + char)
    return text


def build_payload(level):
    unit = "Moons" if level["platformer"] else "Stars"
    icon = "🌙" if level["platformer"] else "⭐"
    fields = [
        ("Creator", escape(level["creator"]), True),
        (unit, f"{icon} {level['stars']}", True),
        ("Rating Tier", level["tier"], True),
        ("Difficulty", level["difficulty"], True),
        ("Song", escape(level["song"]), False),
        ("Level ID", f"```{level['id']}```", False),
    ]
    return {
        "allowed_mentions": {"parse": []},
        "embeds": [{
            "title": escape(level["name"])[:256],
            "description": "A new level has been rated!",
            "color": TIERS[level["tier"]],
            "fields": [{"name": n, "value": v[:1024], "inline": i}
                       for n, v, i in fields],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }],
    }


def send_to_discord(webhook, level):
    """Return True only if Discord accepted the message."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = requests.post(webhook, params={"wait": "true"},
                              json=build_payload(level), timeout=TIMEOUT)
        except requests.RequestException as exc:
            # Never print the exception itself: it can contain the webhook URL.
            # No retry here, since Discord may already have received the message.
            log(f"Discord request failed: {type(exc).__name__}", "warning")
            return False
        if r.ok:
            return True
        if r.status_code != 429:
            log(f"Discord returned HTTP {r.status_code}", "warning")
            return False
        try:
            wait = float(r.json().get("retry_after", 5))
        except (ValueError, TypeError, AttributeError):
            wait = 5.0
        log(f"Rate limited, waiting {wait:.1f}s")
        time.sleep(min(wait, 60) + 0.5)
    return False


def load_seen():
    if not SEEN_FILE.exists():
        return set()
    return {line.strip() for line in SEEN_FILE.read_text().splitlines() if line.strip()}


def save_seen(level_ids):
    existing = SEEN_FILE.read_text() if SEEN_FILE.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    SEEN_FILE.write_text(existing + "".join(f"{i}\n" for i in level_ids))


def main():
    webhook = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not webhook:
        log("DISCORD_WEBHOOK secret is missing.", "error")
        return 1

    body = fetch_response()
    levels = parse_levels(body) if body else []
    if not levels:
        log("No level data this run; will try again next time.", "warning")
        return 0

    seen = load_seen()
    if not seen:
        save_seen([level["id"] for level in reversed(levels)])
        log(f"First run: saved {len(levels)} levels without announcing them.")
        return 0

    new_levels = [lv for lv in reversed(levels) if lv["id"] not in seen]
    log(f"{len(new_levels)} new level(s).")
    if len(new_levels) == len(levels):
        log("Every fetched level is new, so some older ratings may have been missed.",
            "warning")

    for level in new_levels:
        if not send_to_discord(webhook, level):
            log("Stopping; unsent levels will be retried next run.", "warning")
            break
        save_seen([level["id"]])
        log(f"Announced {level['name']} ({level['id']})")
        time.sleep(1.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
