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
        found += [r["name"] for r in batch if not r["private"]]
        if len(batch) < 100:
            return found
        page += 1


def read_repo(login, name, token):
    v = get(f"/repos/{login}/{name}/traffic/views", token)
    c = get(f"/repos/{login}/{name}/traffic/clones", token)
    days = {}
    for kind in (v["views"], c["clones"]):
        for d in kind:
            key = d["timestamp"][:10]
            days[key] = days.get(key, 0) + d["count"]
    return {"o": login, "n": name, "v": v["count"], "vu": v["uniques"],
            "c": c["count"], "cu": c["uniques"], "days": days}


def collect(config, env):
    owners = [(o["login"], env.get(o["token_env"]) or env.get("TRAFFIC_TOKEN")) for o in config["owners"]]
    missing = [o["token_env"] for o in config["owners"] if not (env.get(o["token_env"]) or env.get("TRAFFIC_TOKEN"))]
    if missing:
        raise RuntimeError("missing token: " + ", ".join(missing))
    skip = {x.lower() for x in config["exclude"]}
    jobs = [(o, n, t) for o, t in owners for n in public_repos(o, t) if f"{o}/{n}".lower() not in skip]
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(lambda j: read_repo(*j), jobs))


def summarize(rows, config, now):
    def total(rs):
        return {k: sum(r[k] for r in rs) for k in KEYS}
    days = {}
    for r in rows:
        for d, n in r["days"].items():
            days[d] = days.get(d, 0) + n
    ds = sorted(days)
    while len(ds) > 1 and not days[ds[-1]]:  # GitHub reports the latest days late
        ds.pop()
    ds = ds[-14:] or [now.date().isoformat()]
    zone = dt.timezone(dt.timedelta(hours=config["utc_offset_hours"]))
    return {
        "title": config["title"], "total": total(rows), "days": ds,
        "accounts": [{"n": o["login"], **total([r for r in rows if r["o"] == o["login"]])} for o in config["owners"]],
        "top": sorted(rows, key=lambda r: (-r["vu"], -r["cu"], r["n"]))[:config["top"]],
        "updated": f"{now.astimezone(zone):%b %-d %H:%M} {config['utc_offset_label']}",
    }


def fmt(d):
    return dt.date.fromisoformat(d).strftime("%b %-d")


TH={'light':dict(bg='#ffffff',bd='#d1d9e0',tx='#1f2328',mu='#59636e',ln='#e4e8ec',a='#2a78d6',b='#eb6834'),
    'dark':dict(bg='#0d1117',bd='#30363d',tx='#f0f6fc',mu='#9198a1',ln='#262c34',a='#3987e5',b='#d95926')}


def card(W, t, data):
    T, acc, top, ds = data["total"], data["accounts"], data["top"], data["days"]
    q=TH[t] if t in TH else {k:f'var(--{k})' for k in TH['light']};wide=W>600;P=28 if wide else 20;R=W-P;s=[];e=html.escape
    def tx(x,y,v,c='tx',z=13,a='start',w=400): s.append(f'<text x="{x:.1f}" y="{y:.1f}" fill="{q[c]}" font-size="{z}" text-anchor="{a}" font-weight="{w}">{e(str(v))}</text>')
    def line(y,x1=P,x2=R): s.append(f'<path d="M{x1:.1f} {y}H{x2:.1f}" stroke="{q["ln"]}"/>')
    def bar(x,y,w,c,i):
        if w>0: s.append(f'<rect x="{x:.1f}" y="{y}" width="{max(w,3):.1f}" height="8" rx="2" fill="{q[c]}"/>')
    y=P+14
    s.append(f'<text x="{P}" y="{y}" font-size="14" font-weight="600" fill="{q["tx"]}">{e(data["title"])}<tspan fill="{q["mu"]}" font-weight="400"> $ </tspan>repo-pulse<tspan class="k" fill="{q["a"]}"> ▍</tspan></text>')
    tx(R,y,f'{fmt(ds[0])} – {fmt(ds[-1])}','mu',12,'end')
    y+=18;line(y)
    # headline numbers
    n=4 if wide else 2;cw=(R-P)/n
    for i,(l,k,c) in enumerate((('visitors','vu','a'),('views','v','a'),('cloners','cu','b'),('clones','c','b'))):
        x=P+cw*(i%n);yy=y+46+(i//n)*62
        tx(x,yy,f'{T[k]:,}','tx',32,w=600)
        s.append(f'<rect x="{x}" y="{yy+11}" width="8" height="8" rx="2" fill="{q[c]}"/>');tx(x+14,yy+19,l,'mu',12)
    y+=46+(4//n-1)*62+60
    c1,c2=(P+236,P+430) if wide else (P,P+(R-P)/2+8)
    bm=110 if wide else (R-P)/2-50
    def table(title,rs,y):
        tx(P,y,title,'tx',13,w=600)
        if wide:
            tx(c1,y,'visitors','mu',12);tx(c2,y,'cloners','mu',12);tx(R-84,y,'views','mu',12,'end');tx(R,y,'clones','mu',12,'end')
        else: y+=20;tx(c1,y,'visitors','mu',12);tx(c2,y,'cloners','mu',12)
        y+=11;line(y);mv=max([r['vu'] for r in rs]+[1]);mc=max([r['cu'] for r in rs]+[1])
        for i,r in enumerate(rs):
            y+=25;tx(P,y,r['n'],'tx',13)
            if not wide:y+=17
            for x,k,m,c in((c1,'vu',mv,'a'),(c2,'cu',mc,'b')):
                w=r[k]/m*bm;bar(x,y-8.5,w,c,i);tx(x+(max(w,3)+8 if r[k] else 0),y,r[k],'tx' if r[k] else 'mu',12)
            if wide: tx(R-84,y,r['v'],'mu',12,'end');tx(R,y,r['c'],'mu',12,'end')
            if not wide:y+=3
        return y+38
    y=table('accounts',acc,y);y=table('top repositories',top,y)
    y-=12;line(y);y+=22
    tx(P,y,'public repos, last 14 reported days' if wide else 'public repos, 14 days','mu',11);tx(R,y,'updated '+data["updated"],'mu',11,'end')
    H=y+20
    css="text{font-family:ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace}@media(prefers-reduced-motion:no-preference){.k{animation:k 1.2s steps(1) 5}}@keyframes k{50%{opacity:0}}"
    if t not in TH:  # follows the viewer's system theme
        root=lambda m:':root{'+''.join(f'--{k}:{v};' for k,v in TH[m].items())+'}'
        css=root('light')+'@media(prefers-color-scheme:dark){'+root('dark')+'}'+css
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{T["vu"]} visitors, {T["v"]} views, {T["cu"]} cloners, {T["c"]} clones"><style>{css}</style><rect x=".5" y=".5" width="{W-1}" height="{H-1}" rx="8" fill="{q["bg"]}" stroke="{q["bd"]}"/>{"".join(s)}</svg>'
    svg=re.sub(r'fill="(var\(--\w+\))" stroke="(var\(--\w+\))"',r'style="fill:\1;stroke:\2"',svg)
    return re.sub(r'(fill|stroke)="(var\(--\w+\))"',r'style="\1:\2"',svg)


def main():
    config = json.loads((ROOT / "config.json").read_text())
    try:
        rows = collect(config, os.environ)
    except RuntimeError as err:
        sys.exit(f"error: {err}")
    data = summarize(rows, config, dt.datetime.now(dt.timezone.utc))
    out = ROOT / "cards"
    out.mkdir(exist_ok=True)
    # One phone card for both themes: when a viewer pins a theme, GitHub rewrites any
    # <source> that mentions a color scheme and drops its max-width condition.
    for name, width, theme in (("wide-light", 840, "light"), ("wide-dark", 840, "dark"), ("narrow", 400, "auto")):
        (out / f"traffic-{name}.svg").write_text(card(width, theme, data) + "\n")
    print(f"{len(rows)} public repositories, totals {data['total']}")


if __name__ == "__main__":
    main()
