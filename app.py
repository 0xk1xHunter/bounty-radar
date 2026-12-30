#!/usr/bin/env python3
"""Bounty Radar — Dropzyra's personal deadline + GitHub agent.

Runs on a Fly.io Sprite. Reads GitHub through the Sprites GitHub connector
gateway: the OAuth token lives in the organization, never on this Sprite,
and this code never sends an Authorization header.

Stdlib only. Endpoints: / (dashboard), /api/briefing (JSON), /healthz.
"""
import html
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = int(os.environ.get("PORT", "8080"))
DATA_FILE = os.environ.get("DATA_FILE", os.path.join(os.path.dirname(__file__), "deadlines.json"))
CACHE_TTL = 300

# Real lanes Boss is tracking (public-safe: names + dates only).
SEED = [
    {"title": "ZOKA bug bounty — reply check", "due": "2026-12-31", "kind": "bug bounty", "note": "3 business day SLA"},
    {"title": "make.fun Letter Harvest — result", "due": "2026-12-31", "kind": "bounty", "note": "check evening"},
    {"title": "ASUS giveaway — last day", "due": "2026-12-31", "kind": "giveaway", "note": "daily entries"},
    {"title": "Transit Finance — winners", "due": "2027-01-01", "kind": "bounty", "note": "1,000 USDC / 30"},
    {"title": "Flova x HappyWan — deadline", "due": "2027-01-01", "kind": "contest", "note": "2-min video"},
    {"title": "TokenPocket — winners", "due": "2027-01-08", "kind": "bounty", "note": "1,000 USDC / 30"},
    {"title": "Long Tail Bonus — winners", "due": "2027-01-12", "kind": "bounty", "note": "$2,000 USDC pool"},
    {"title": "AI Story Lab script — deadline", "due": "2027-01-17", "kind": "contest", "note": "submitted early"},
    {"title": "PicLumen x HappyWan — winners", "due": "2027-01-21", "kind": "contest", "note": "reply within 7 days"},
    {"title": "CapCut x Dribbble — winners", "due": "2027-01-25", "kind": "contest", "note": "Skills submitted"},
    {"title": "Codegeist — winners", "due": "2027-02-15", "kind": "hackathon", "note": "Triage Copilot"},
]

_lock = threading.Lock()
_cache = {"at": 0.0, "data": None}
_gateway = {"url": None, "checked": 0.0}


def load_deadlines():
    try:
        with open(DATA_FILE) as f:
            items = json.load(f)
        if isinstance(items, list) and items:
            return items
    except Exception:
        pass
    return list(SEED)


def save_deadlines(items):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(items, f, indent=1)
    os.replace(tmp, DATA_FILE)


def days_left(due, today=None):
    today = today or datetime.now(timezone.utc).date()
    try:
        d = datetime.strptime(due, "%Y-%m-%d").date()
    except ValueError:
        return None
    return (d - today).days


def discover_gateway():
    """Ask sprite-env for the GitHub connector gateway. Cached 10 min."""
    env_url = os.environ.get("GITHUB_GATEWAY_BASE_URL")
    if env_url:
        return env_url.rstrip("/")
    now = time.time()
    if _gateway["url"] and now - _gateway["checked"] < 600:
        return _gateway["url"]
    try:
        out = subprocess.run(
            ["sprite-env", "connectors", "find", "github"],
            capture_output=True, text=True, timeout=20,
        )
        data = json.loads(out.stdout or "{}")
        conn = data.get("connector") or {}
        url = conn.get("gateway_base_url")
        if data.get("match") == "connected" and url:
            _gateway.update(url=url.rstrip("/"), checked=now)
            return _gateway["url"]
        _gateway.update(url=None, checked=now)
    except Exception:
        pass
    return None


def gh_get(gateway, path):
    req = urllib.request.Request(
        gateway + path,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "bounty-radar"},
    )  # deliberately no Authorization header: gateway attaches the credential
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def github_briefing():
    gateway = discover_gateway()
    if not gateway:
        return {"connected": False, "detail": "GitHub connector not connected to this Sprite yet"}
    try:
        user = gh_get(gateway, "/user")
        repos = gh_get(gateway, "/user/repos?sort=updated&per_page=100")
        notifs = gh_get(gateway, "/notifications?per_page=50")
        assigned = gh_get(gateway, "/issues?filter=assigned&state=open&per_page=50")
    except Exception as e:
        return {"connected": False, "detail": f"connector call failed: {type(e).__name__}"}
    recent = [
        {"name": r.get("full_name"), "updated": (r.get("updated_at") or "")[:10],
         "open_issues": r.get("open_issues_count", 0), "private": bool(r.get("private"))}
        for r in repos[:8]
    ]
    return {
        "connected": True,
        "login": user.get("login"),
        "public_repos": user.get("public_repos"),
        "followers": user.get("followers"),
        "unread_notifications": len(notifs),
        "assigned_open": len(assigned),
        "recent_repos": recent,
    }


def briefing():
    now = time.time()
    with _lock:
        if _cache["data"] and now - _cache["at"] < CACHE_TTL:
            return _cache["data"]
    items = []
    for it in load_deadlines():
        dl = days_left(it.get("due", ""))
        items.append({**it, "days_left": dl})
    items.sort(key=lambda x: (x["days_left"] is None, x["days_left"]))
    upcoming = [i for i in items if i["days_left"] is not None and i["days_left"] >= 0]
    gh = github_briefing()
    actions = []
    for i in upcoming[:3]:
        when = "TODAY" if i["days_left"] == 0 else f"in {i['days_left']}d"
        actions.append(f"{i['title']} — {when}")
    if gh.get("connected"):
        if gh["unread_notifications"]:
            actions.append(f"Clear {gh['unread_notifications']} unread GitHub notification(s)")
        if gh["assigned_open"]:
            actions.append(f"{gh['assigned_open']} open issue(s) assigned to you")
    data = {
        "agent": "Bounty Radar",
        "owner": "Dropzyra",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "deadlines": items,
        "next_up": upcoming[0] if upcoming else None,
        "github": gh,
        "suggested_actions": actions,
    }
    with _lock:
        _cache.update(at=now, data=data)
    return data


def esc(x):
    return html.escape(str(x if x is not None else ""))


def render(d):
    rows = []
    for i in d["deadlines"]:
        dl = i["days_left"]
        badge = "done" if dl is None or dl < 0 else ("TODAY" if dl == 0 else f"{dl}d left")
        cls = "hot" if dl is not None and 0 <= dl <= 2 else ("warm" if dl is not None and dl <= 7 else "")
        rows.append(
            f'<tr class="{cls}"><td>{esc(i["due"])}</td><td><b>{esc(i["title"])}</b>'
            f'<div class="note">{esc(i.get("note",""))}</div></td>'
            f'<td>{esc(i.get("kind",""))}</td><td class="badge">{esc(badge)}</td></tr>'
        )
    gh = d["github"]
    if gh.get("connected"):
        repos = "".join(
            f'<li>{esc(r["name"])} <span class="note">updated {esc(r["updated"])}'
            f'{" · private" if r["private"] else ""}</span></li>' for r in gh["recent_repos"]
        )
        gh_html = (
            f'<p>GitHub <b>@{esc(gh["login"])}</b> via Sprites connector — '
            f'{esc(gh["public_repos"])} public repos, {esc(gh["unread_notifications"])} unread '
            f'notifications, {esc(gh["assigned_open"])} assigned open issues.</p><ul>{repos}</ul>'
        )
    else:
        gh_html = f'<p class="note">GitHub connector: {esc(gh.get("detail"))}</p>'
    actions = "".join(f"<li>{esc(a)}</li>" for a in d["suggested_actions"]) or "<li>All clear.</li>"
    nxt = d["next_up"]
    nxt_html = (
        f'<div class="next">Next up: <b>{esc(nxt["title"])}</b> — {esc(nxt["due"])} '
        f'({esc(nxt["days_left"])}d)</div>' if nxt else ""
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bounty Radar — Dropzyra's personal agent</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0b1020;color:#e8ecf8;margin:0;padding:24px}}
main{{max-width:860px;margin:auto}} h1{{margin:0 0 4px}} .sub{{color:#9aa7c7;margin:0 0 18px}}
.card{{background:#141b33;border:1px solid #26315c;border-radius:14px;padding:18px;margin:16px 0}}
.next{{background:#1d2a52;border-radius:10px;padding:12px 16px}}
table{{width:100%;border-collapse:collapse}} td{{padding:9px 6px;border-bottom:1px solid #26315c;vertical-align:top}}
tr.hot td{{background:#3a1626}} tr.warm td{{background:#33270f}}
.badge{{white-space:nowrap;font-weight:700}} .note{{color:#9aa7c7;font-size:.88em}}
input,select,button{{padding:9px;border-radius:8px;border:1px solid #26315c;background:#0b1020;color:#e8ecf8}}
button{{background:#2f6fed;border:0;cursor:pointer}} a{{color:#7fb0ff}}
</style></head><body><main>
<h1>🎯 Bounty Radar</h1>
<p class="sub">Dropzyra's personal agent, living on a Fly.io Sprite. It tracks every
bounty / contest / hackathon deadline and reads GitHub live through the Sprites
GitHub connector — the token never enters the Sprite.</p>
{nxt_html}
<div class="card"><h2>Do next</h2><ul>{actions}</ul></div>
<div class="card"><h2>Deadlines</h2><table>{''.join(rows)}</table>
<form method="post" action="/add" style="margin-top:14px;display:flex;gap:8px;flex-wrap:wrap">
<input name="title" placeholder="New deadline title" maxlength="90" required>
<input name="due" type="date" required>
<select name="kind"><option>bounty</option><option>contest</option><option>hackathon</option><option>bug bounty</option><option>giveaway</option></select>
<button type="submit">Track it</button></form></div>
<div class="card"><h2>GitHub, live via connector</h2>{gh_html}</div>
<p class="note">JSON: <a href="/api/briefing">/api/briefing</a> · Built for Fly.io Hack-mas 2026 ·
generated {esc(d["generated_at"])}</p>
</main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_body(self, code, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/healthz":
            self.send_body(200, "ok", "text/plain")
        elif path == "/api/briefing":
            self.send_body(200, json.dumps(briefing(), indent=1), "application/json")
        elif path == "/":
            self.send_body(200, render(briefing()), "text/html; charset=utf-8")
        else:
            self.send_body(404, "not found", "text/plain")

    def do_POST(self):
        if urlparse(self.path).path != "/add":
            self.send_body(404, "not found", "text/plain")
            return
        length = min(int(self.headers.get("Content-Length") or 0), 4096)
        form = parse_qs(self.rfile.read(length).decode(errors="ignore"))
        title = (form.get("title") or [""])[0].strip()[:90]
        due = (form.get("due") or [""])[0].strip()
        kind = (form.get("kind") or ["bounty"])[0].strip()[:20]
        if title and days_left(due) is not None:
            with _lock:
                items = load_deadlines()
                if len(items) < 60:
                    items.append({"title": title, "due": due, "kind": kind, "note": "added via demo"})
                    save_deadlines(items)
                _cache["data"] = None
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
