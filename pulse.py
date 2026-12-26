#!/usr/bin/env python3
"""Reads GitHub traffic for public repositories and draws the profile cards.

Standard library only. If any account cannot be read, it stops with an error and
leaves the existing cards untouched, so a card never shows partial totals.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

API = "https://api.github.com"
ROOT = Path(__file__).resolve().parent
KEYS = ("vu", "v", "cu", "c")  # visitors, views, cloners, clones


def get(path, token, tries=3):
    req = urllib.request.Request(API + path, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "repo-pulse"})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as err:
            if err.code < 500 or n == tries - 1:
                raise RuntimeError(f"GET {path} returned {err.code}") from None
        except (urllib.error.URLError, TimeoutError) as err:
            if n == tries - 1:
                raise RuntimeError(f"GET {path} failed: {err}") from None
        time.sleep(2 ** n)


def public_repos(login, token):
    found, page = [], 1
    while True:
        batch = get(f"/users/{login}/repos?type=owner&per_page=100&page={page}", token)
        found += [(r["id"], r["name"]) for r in batch if not r["private"]]
        if len(batch) < 100:
            return found
        page += 1


def read_repo(login, repo_id, name, token):
    v = get(f"/repos/{login}/{name}/traffic/views", token)
    c = get(f"/repos/{login}/{name}/traffic/clones", token)
    days = {}
    for i, kind in enumerate((v["views"], c["clones"])):
        for d in kind:
            days.setdefault(d["timestamp"][:10], [0, 0])[i] = d["count"]
    return {"id": repo_id, "o": login, "n": name, "v": v["count"], "vu": v["uniques"],
            "c": c["count"], "cu": c["uniques"], "days": days}


def collect(config, env):
    owners = [(o["login"], env.get(o["token_env"]) or env.get("TRAFFIC_TOKEN")) for o in config["owners"]]
    missing = [o["token_env"] for o in config["owners"] if not (env.get(o["token_env"]) or env.get("TRAFFIC_TOKEN"))]
    if missing:
        raise RuntimeError("missing token: " + ", ".join(missing))
    skip = {x.lower() for x in config["exclude"]}
    jobs = [(o, i, n, t) for o, t in owners for i, n in public_repos(o, t) if f"{o}/{n}".lower() not in skip]
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(lambda j: read_repo(*j), jobs))


def merge_history(history, rows):
    """Adds the latest days to the saved daily [views, clones] of each repository.

    GitHub forgets a day after two weeks. Runs overlap, so a day already saved is
    updated, never added twice. Only repositories that are public now are kept.
    Unique visitors and cloners are left out because daily uniques cannot be summed.
    """
    merged = {}
    for r in sorted(rows, key=lambda r: (r["o"], r["n"])):
        days = dict(history.get(str(r["id"]), {}).get("days", {}))
        for d, new in r["days"].items():
            if any(new):
                days[d] = [max(a, b) for a, b in zip(days.get(d, [0, 0]), new)]
        merged[str(r["id"])] = {"name": f'{r["o"]}/{r["n"]}', "days": dict(sorted(days.items()))}
    return merged


def all_time(history, last_two_weeks):
    """Returns saved totals, or None while they add nothing to the two-week numbers."""
    days = [(d, *n) for repo in history.values() for d, n in repo["days"].items()]
    v, c = sum(d[1] for d in days), sum(d[2] for d in days)
    if v <= last_two_weeks["v"] and c <= last_two_weeks["c"]:
        return None
    return {"v": v, "c": c, "since": f"{dt.date.fromisoformat(min(days)[0]):%b %-d, %Y}"}


def summarize(rows, config, now, history):
    def total(rs):
        return {k: sum(r[k] for r in rs) for k in KEYS}
    days = {}
    for r in rows:
        for d, n in r["days"].items():
            days[d] = days.get(d, 0) + sum(n)
    ds = sorted(days)
    while len(ds) > 1 and not days[ds[-1]]:  # GitHub reports the latest days late
        ds.pop()
    ds = ds[-14:] or [now.date().isoformat()]
    zone = dt.timezone(dt.timedelta(hours=config["utc_offset_hours"]))
    return {
        "title": config["title"], "total": total(rows), "all": all_time(history, total(rows)), "days": ds,
        "accounts": [{"n": o["login"], **total([r for r in rows if r["o"] == o["login"]])} for o in config["owners"]],
        "top": sorted(rows, key=lambda r: (-r["cu"], -r["v"], r["n"]))[:config["top"]],
        "updated": f"{now.astimezone(zone):%b %-d %H:%M} {config['utc_offset_label']}",
    }


def fmt(d):
    return dt.date.fromisoformat(d).strftime("%b %-d")


TH = {"light": dict(bg="#ffffff", tx="#1f2328", mu="#59636e", ln="#d1d9e0", a="#1f2328", b="#818b98"),
      "dark": dict(bg="#0d1117", tx="#f0f6fc", mu="#9198a1", ln="#30363d", a="#f0f6fc", b="#7d8590")}
FONT = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
AUTO = {k: f"var(--{k})" for k in TH["light"]}  # phone rows follow the system theme
VARS = ":root{" + "".join(f"--{k}:{v};" for k, v in TH["light"].items()) + "}@media(prefers-color-scheme:dark){:root{" + "".join(f"--{k}:{v};" for k, v in TH["dark"].items()) + "}}"


class Piece:
    def __init__(s, W, H, q): s.W, s.H, s.q, s.o = W, H, q, []
    def t(s, x, y, v, c="tx", z=13, a="start", w=400):
        s.o.append(f'<text x="{x:.1f}" y="{y:.1f}" fill="{s.q[c]}" font-size="{z}" text-anchor="{a}" font-weight="{w}">{html.escape(str(v))}</text>')
    def rect(s, x, y, w, h, c, r=0): s.o.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{h}" rx="{r}" fill="{s.q[c]}"/>')
    def svg(s): return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{s.W}" height="{s.H}" viewBox="0 0 {s.W} {s.H}"><style>text{{font-family:{FONT}}}</style>'
                        f'<rect width="{s.W}" height="{s.H}" fill="{s.q["bg"]}"/>{"".join(s.o)}</svg>')


def cols(W):
    """Returns where the cloner bars start, their longest width, and the right edge of the views column."""
    return (250, 330, W - 84) if W > 600 else (0, W / 2 + 10, W - 70)


def head(W, q, D):
    wide, saved = W > 600, D["all"]; extra = 20 if saved else 0
    p = Piece(W, 104 + extra if wide else 166 + 2 * extra, q)
    p.o.append(f'<text x="0" y="15" font-size="14" font-weight="600" fill="{q["tx"]}">{html.escape(D["title"])}<tspan fill="{q["mu"]}" font-weight="400"> $ </tspan>repo-pulse</text>')
    p.t(W, 15, f'{fmt(D["days"][0])} – {fmt(D["days"][-1])}', "mu", 12, "end")
    n = 4 if wide else 2
    for i, (l, k, c) in enumerate((("visitors", "vu", "a"), ("views", "v", "a"), ("cloners", "cu", "b"), ("clones", "c", "b"))):
        x, y = W / n * (i % n), 64 + i // n * (62 + extra)
        p.t(x, y, f"{D["total"][k]:,}", "tx", 32, w=600); p.rect(x, y + 11, 8, 8, c, 2); p.t(x + 14, y + 19, l, "mu", 12)
        if saved and k in saved: p.t(x, y + 39, f'{saved[k]:,} since {saved["since"]}', "mu", 12)
    return p


def section(W, q, title, note):
    p = Piece(W, 88, q); x, _, views = cols(W)
    p.rect(0, 24, W, 2, "tx"); p.t(0, 50, title, "tx", 16, w=600); p.t(W, 50, note, "mu", 12, "end")
    p.t(x, 76, "cloners", "mu", 12); p.t(views, 76, "views", "mu", 12, "end"); p.t(W, 76, "clones", "mu", 12, "end")
    p.rect(0, 86, W, 1, "ln")
    return p


def row(W, q, r, most):
    wide = W > 600; p = Piece(W, 27 if wide else 45, q); x, longest, views = cols(W); y = 18 if wide else 35
    p.o.append(f'<text x="0" y="18" font-size="13" fill="{q["tx"]}">{html.escape(r["n"])}<tspan fill="{q["mu"]}" dx="6">↗</tspan></text>')
    w = max(r["cu"] / most * longest, 3) if r["cu"] else 0
    if w: p.rect(x, y - 8.5, w, 8, "b", 2)
    p.t(x + (w + 8 if w else 0), y, r["cu"], "tx" if w else "mu", 12)
    p.t(views, y, r["v"], "mu", 12, "end"); p.t(W, y, r["c"], "mu", 12, "end")
    return p


def foot(W, q, D):
    p = Piece(W, 40, q); p.t(0, 30, "public repos, 14 days", "mu", 11); p.t(W, 30, "updated " + D["updated"], "mu", 11, "end"); return p


def describe(r):
    return f'{r["cu"]} cloners, {r["v"]} views, {r["c"]} clones'


def pieces(D):
    """Yields (file name, link, alt text, draw function) from top to bottom."""
    def rows(rs, prefix, path):
        most = max([r["cu"] for r in rs] + [1])
        for r in rs:
            yield (prefix + path(r).replace("/", "-"), "https://github.com/" + path(r), f'{r["n"]}: {describe(r)}',
                   lambda W, q, r=r: row(W, q, r, most))
    A, R = D["accounts"], D["top"]
    yield "head", "https://github.com/finddme/repo-pulse", f'{D["total"]["vu"]} visitors, {describe(D["total"])}', lambda W, q: head(W, q, D)
    yield "accounts", None, "Accounts", lambda W, q: section(W, q, "Accounts", len(A))
    yield from rows(A, "account-", lambda r: r["n"])
    yield "top", None, "Top repositories", lambda W, q: section(W, q, "Top repositories", len(R))
    yield from rows(R, "repo-", lambda r: f'{r["o"]}/{r["n"]}')
    yield "foot", None, "Updated " + D["updated"], lambda W, q: foot(W, q, D)


def build(D):
    """Returns the image files and the markup that stacks them.

    An image can carry only one link, so every row is its own image. The phone
    version is one file for both themes: when a viewer pins a theme, GitHub
    rewrites any <source> that mentions a color scheme and drops its max-width.
    """
    files, markup = {}, []
    for name, href, alt, draw in pieces(D):
        for theme in TH:
            files[f"{name}-wide-{theme}.svg"] = draw(840, TH[theme]).svg()
        narrow = re.sub(r'fill="(var\(--\w+\))"', r'style="fill:\1"', draw(400, AUTO).svg())
        files[f"{name}-narrow.svg"] = narrow.replace("<style>", "<style>" + VARS)
        pic = (f'<picture><source media="(max-width: 600px)" srcset="cards/{name}-narrow.svg">'
               f'<source media="(prefers-color-scheme: dark)" srcset="cards/{name}-wide-dark.svg">'
               f'<img align="top" width="100%" alt="{html.escape(alt)}" src="cards/{name}-wide-light.svg"></picture>')
        markup.append(f'<a href="{href}">{pic}</a>' if href else pic)
    return files, "".join(markup)


def main():
    config = json.loads((ROOT / "config.json").read_text())
    try:
        rows = collect(config, os.environ)
    except RuntimeError as err:
        sys.exit(f"error: {err}")
    saved = ROOT / "history.json"
    history = merge_history(json.loads(saved.read_text()) if saved.exists() else {}, rows)
    saved.write_text(json.dumps(history, indent=1) + "\n")
    data = summarize(rows, config, dt.datetime.now(dt.timezone.utc), history)
    files, markup = build(data)
    out = ROOT / "cards"
    out.mkdir(exist_ok=True)
    for old in out.glob("*.svg"):
        old.unlink()
    for name, svg in files.items():
        (out / name).write_text(svg + "\n")
    (out / "card.html").write_text(markup + "\n")
    (out / "summary.json").write_text(json.dumps({"two_weeks": data["total"], "all_time": data["all"]}, indent=1) + "\n")
    readme = ROOT / "README.md"
    readme.write_text(re.sub(r"(<!-- PULSE:START -->\n).*?(<!-- PULSE:END -->)",
                             lambda m: f"{m[1]}{markup}\n{m[2]}", readme.read_text(), flags=re.S))
    print(f"{len(rows)} public repositories, totals {data['total']}")


if __name__ == "__main__":
    main()
