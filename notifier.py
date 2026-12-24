#!/usr/bin/env python3
"""Announce newly rated Geometry Dash levels to a Discord webhook."""

import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

GD_URL = "http://www.boomlings.com/database/getGJLevels21.php"
SEEN_FILE = Path(__file__).with_name("seen.txt")
TIMEOUT = 20
ATTEMPTS = 3

OFFICIAL_SONGS = [
    ("Stereo Madness", "ForeverBound"), ("Back On Track", "DJVI"),
    ("Polargeist", "Step"), ("Dry Out", "DJVI"), ("Base After Base", "DJVI"),
    ("Cant Let Go", "DJVI"), ("Jumper", "Waterflame"),
    ("Time Machine", "Waterflame"), ("Cycles", "DJVI"), ("xStep", "DJVI"),
    ("Clutterfunk", "Waterflame"), ("Theory of Everything", "DJ-Nate"),
    ("Electroman Adventures", "Waterflame"), ("Clubstep", "DJ-Nate"),
    ("Electrodynamix", "DJ-Nate"), ("Hexagon Force", "Waterflame"),
    ("Blast Processing", "Waterflame"), ("Theory of Everything 2", "DJ-Nate"),
    ("Geometrical Dominator", "Waterflame"), ("Deadlocked", "F-777"),
    ("Fingerdash", "MDK"), ("Dash", "MDK"),
]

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


def pairs(text, separator):
    """Turn 'k<sep>v<sep>k<sep>v' into a dict."""
    parts = text.split(separator)
    return dict(zip(parts[::2], parts[1::2]))


def fetch_response():
    """Return the raw server response, or None if the server is unavailable."""
    data = {
        "gameVersion": "22",
        "binaryVersion": "45",
        "secret": "Wmfd2893gb7",
        "type": "11",
        "page": "0",
    }
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = requests.post(GD_URL, data=data, headers={"User-Agent": ""},
                              timeout=TIMEOUT)
            body = r.text.strip()
            if r.status_code == 200 and "#" in body:
                return body
            log(f"Attempt {attempt}: HTTP {r.status_code}, body {body[:80]!r}")
            if "1005" in body or "1020" in body:
                log("Boomlings/Cloudflare is blocking this runner's IP.", "warning")
                return None
        except requests.RequestException as exc:
            log(f"Attempt {attempt}: {type(exc).__name__}")
        if attempt < ATTEMPTS:
            time.sleep(5 * attempt)
    return None


def parse_levels(body):
    """Parse the response into a list of level dicts, newest first."""
    sections = body.split("#")
    if len(sections) < 3:
        return []

    creators = {}
    for entry in sections[1].split("|"):
        fields = entry.split(":")
        if len(fields) >= 2:
            creators[fields[0]] = fields[1]

    # Songs are separated by "~:~"; "~|~" separates fields inside one song.
    songs = {}
    for entry in sections[2].split("~:~"):
        song = pairs(entry, "~|~")
        if "1" in song:
            songs[song["1"]] = (song.get("2", "Unknown"), song.get("4", "Unknown"))

    levels = []
    for entry in sections[0].split("|"):
        level = pairs(entry, ":")
        level_id = level.get("1", "")
        if not level_id.isdigit():
            continue

        custom_id = level.get("35", "0")
        if custom_id not in ("", "0"):
            song = songs.get(custom_id)
            song_text = f"{song[0]} by {song[1]}" if song else f"Newgrounds #{custom_id}"
        else:
            index = to_int(level.get("12"), -1)
            if 0 <= index < len(OFFICIAL_SONGS):
                song_text = "{} by {}".format(*OFFICIAL_SONGS[index])
            else:
                song_text = "Unknown"

        levels.append({
            "id": level_id,
            "name": level.get("2") or "Unnamed",
            "creator": creators.get(level.get("6"), "Unknown"),
            "stars": to_int(level.get("18")),
            "platformer": to_int(level.get("15")) == 5,
            "difficulty": difficulty_name(level),
            "tier": tier_name(level),
            "song": song_text,
        })
    return levels


def tier_name(level):
    epic = to_int(level.get("42"))
    if epic in (1, 2, 3):
        return ("Epic", "Legendary", "Mythic")[epic - 1]
    return "Featured" if to_int(level.get("19")) > 0 else "Star Rate"


def difficulty_name(level):
    if to_int(level.get("17")):
        demons = {3: "Easy", 4: "Medium", 5: "Insane", 6: "Extreme"}
        return f"{demons.get(to_int(level.get('43')), 'Hard')} Demon"
    if to_int(level.get("25")):
        return "Auto"
    names = {10: "Easy", 20: "Normal", 30: "Hard", 40: "Harder", 50: "Insane"}
    return names.get(to_int(level.get("9")), "N/A")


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
