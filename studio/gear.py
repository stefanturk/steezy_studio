"""The "Gear" list: hardware the Steezy apps can run on or drive, read from gear.json.

Never raises: a missing or broken file is just an empty list, so the Gear panel says
"nothing here" instead of the Studio showing an error.
"""
from __future__ import annotations

import json
import os
import webbrowser
from typing import Optional

DEFAULT_GEAR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gear.json")
_TEXT = ("name", "what", "price")


def _https(url: object) -> bool:
    return isinstance(url, str) and url.startswith("https://")


def load_gear(path: Optional[str] = None) -> dict:
    try:
        with open(path or DEFAULT_GEAR) as f:
            raw = json.load(f)
        buckets = [dict(id=str(b["id"]), title=str(b["title"]), blurb=str(b.get("blurb") or ""), tip=str(b.get("tip") or ""))
                   for b in raw["buckets"] if isinstance(b, dict)]
        raw_items = [i for i in raw["items"] if isinstance(i, dict)]
    except (OSError, ValueError, KeyError, TypeError):
        return {"buckets": [], "items": []}
    items = []
    for i in raw_items:
        if not (_https(i.get("url")) and all(isinstance(i.get(k), str) and i[k] for k in _TEXT)):
            continue
        item = {k: i[k] for k in _TEXT}
        item.update(url=i["url"], bucket=str(i.get("bucket") or ""))
        see = i.get("see_also")
        if isinstance(see, dict) and _https(see.get("url")):
            item["see_also"] = {"label": str(see.get("label") or "More"), "url": see["url"],
                                "note": str(see.get("note") or "")}
        items.append(item)
    known = {b["id"] for b in buckets}
    items = [i for i in items if i["bucket"] in known]
    used = {i["bucket"] for i in items}
    return {"buckets": [b for b in buckets if b["id"] in used], "items": items}


def open_link(url: str) -> dict:
    """Open a Gear link in the browser. Only https links, so a bad gear.json can't open anything else."""
    if not _https(url):
        return {"ok": False}
    try:
        return {"ok": bool(webbrowser.open(url))}
    except webbrowser.Error:
        return {"ok": False}
