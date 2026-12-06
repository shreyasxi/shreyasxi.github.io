#!/usr/bin/env python3
"""Build a small static dataset from the public Substack Notes profile.

Substack does not document this endpoint as a public integration API. The script
uses the same unauthenticated profile activity endpoint as the public Notes page
and fails closed when its response shape changes.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


HANDLE = "shreynomics"
API_ROOT = "https://substack.com/api/v1"
PROFILE_LIMIT = 24
MAX_PAGES = 24
EXCERPT_LENGTH = 420


def fetch_json(url):
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "shreyasxi.github.io Notes sync",
        },
    )
    try:
        with urlopen(request, timeout=25) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError("Substack returned HTTP {} for {}".format(error.code, url)) from error
    except URLError as error:
        raise RuntimeError("Could not reach Substack: {}".format(error.reason)) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Substack returned a response that was not valid JSON") from error


def excerpt_for(text):
    text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)*", "\n\n", (text or "").strip())
    if len(text) <= EXCERPT_LENGTH:
        return text
    prefix = text[:EXCERPT_LENGTH]
    boundary = prefix.rfind(" ")
    if boundary > EXCERPT_LENGTH * 0.7:
        prefix = prefix[:boundary]
    return prefix.rstrip() + "…"


def attachment_label(attachments):
    for attachment in attachments or []:
        kind = attachment.get("type")
        if kind == "image":
            return "Includes an image"
        if kind == "link":
            metadata = attachment.get("linkMetadata") or {}
            title = (metadata.get("title") or "").strip()
            return title[:140] if title else "Includes a link"
        if kind == "publication_recommendation":
            return "Publication recommendation"
    return ""


def is_original_note(item, profile_id):
    if item.get("type") != "comment":
        return False
    if (item.get("context") or {}).get("type") != "note":
        return False

    comment = item.get("comment") or {}
    if comment.get("user_id") != profile_id:
        return False
    if comment.get("ancestor_path"):
        return False
    return bool(comment.get("id") and comment.get("date"))


def collect_notes(profile_id):
    notes = {}
    cursor = None
    seen_cursors = set()

    for _ in range(MAX_PAGES):
        query = urlencode({"cursor": cursor}) if cursor else ""
        url = "{}/reader/feed/profile/{}".format(API_ROOT, profile_id)
        if query:
            url += "?" + query

        payload = fetch_json(url)
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            raise RuntimeError("Substack's profile feed response has an unexpected shape")

        for item in payload["items"]:
            if not is_original_note(item, profile_id):
                continue
            comment = item["comment"]
            note_id = str(comment["id"])
            notes[note_id] = {
                "date": comment["date"],
                "excerpt": excerpt_for(comment.get("body") or ""),
                "attachment_label": attachment_label(comment.get("attachments")),
                "url": "https://substack.com/@{}/note/c-{}".format(HANDLE, note_id),
            }
            if len(notes) >= PROFILE_LIMIT:
                break

        if len(notes) >= PROFILE_LIMIT:
            break

        cursor = payload.get("nextCursor")
        if not cursor or cursor in seen_cursors:
            break
        seen_cursors.add(cursor)

    ordered = sorted(notes.values(), key=lambda note: note["date"], reverse=True)
    return ordered[:PROFILE_LIMIT]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default="_data/substack_notes.json",
        help="JSON output path (default: _data/substack_notes.json)",
    )
    args = parser.parse_args()

    profile = fetch_json("{}/user/{}/public_profile".format(API_ROOT, HANDLE))
    profile_id = profile.get("id") if isinstance(profile, dict) else None
    if not isinstance(profile_id, int):
        raise RuntimeError("Substack's public profile response did not include a numeric id")
    if profile.get("handle") != HANDLE:
        raise RuntimeError("The Substack profile handle did not match {}".format(HANDLE))

    notes = collect_notes(profile_id)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(
        json.dumps(notes, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    print("Synced {} original Notes from @{}.".format(len(notes), HANDLE))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print("Notes sync failed: {}".format(error), file=sys.stderr)
        sys.exit(1)
