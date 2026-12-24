#!/usr/bin/env python3
"""Build project-map/index.html from _data/project-map.json.

    python3 scripts/build-project-map.py [data.json] [output.html]

Standard library only. Layout is automatic: phases are columns, packages stack
inside their phase, and arrows come from each task's "needs" list.
"""
import json
import sys
import textwrap
from datetime import date
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS = {"todo": "To do", "doing": "In progress", "blocked": "Blocked", "done": "Done"}
PRIORITY = {"high": "High", "medium": "Medium", "low": "Low"}
KINDS = {"work": "work package", "external": "outside party", "milestone": "milestone"}

# Diagram measurements, in SVG units.
NODE_W, PAD, GUTTER, MARGIN = 216, 16, 76, 8
HEAD, GAP, LINE, CHIP_H, CHIP_GAP, TRACK = 40, 34, 18, 24, 6, 12


def esc(value):
    # Braces are escaped too, so task text can never be read as Liquid by Jekyll.
    return escape(str(value)).replace("{", "&#123;").replace("}", "&#125;")


def validate(d):
    """Return (errors, warnings), naming the entry that needs fixing."""
    errors, warnings = [], []
    for key in ("title", "summary", "phases", "packages", "tasks"):
        if not d.get(key):
            errors.append(f'"{key}" is missing or empty')
    if errors:
        return errors, warnings

    def check(kind, items, required):
        seen = set()
        for i, item in enumerate(items, 1):
            name = f"{kind} {item.get('id') or f'number {i}'}"
            errors.extend(f'{name}: "{k}" is missing' for k in required if not item.get(k))
            iid = item.get("id")
            if iid and not (isinstance(iid, str) and iid.isascii() and iid.replace("-", "").isalnum()):
                errors.append(f"{name}: id may only use letters, digits and hyphens")
            if iid in seen:
                errors.append(f"{name}: id is used twice")
            seen.add(iid)
        return seen

    phases = check("phase", d["phases"], ("id", "name"))
    packages = check("package", d["packages"], ("id", "phase", "name"))
    tasks = check("task", d["tasks"], ("id", "package", "title", "owner", "due", "status", "priority"))
    if errors:
        return errors, warnings

    for p in d["packages"]:
        if p["phase"] not in phases:
            errors.append(f"package {p['id']}: unknown phase {p['phase']}")
        if p.get("kind", "work") not in KINDS:
            errors.append(f"package {p['id']}: kind must be one of {', '.join(KINDS)}")
    for t in d["tasks"]:
        name = f"task {t['id']}"
        if t["package"] not in packages:
            errors.append(f"{name}: unknown package {t['package']}")
        if t["status"] not in STATUS:
            errors.append(f"{name}: status must be one of {', '.join(STATUS)}")
        if t["priority"] not in PRIORITY:
            errors.append(f"{name}: priority must be one of {', '.join(PRIORITY)}")
        try:
            t["due"] = date.fromisoformat(t["due"]).isoformat()
        except (TypeError, ValueError):
            errors.append(f"{name}: due must be a date like 2027-01-31")
        if not isinstance(t.setdefault("needs", []), list):
            errors.append(f'{name}: "needs" must be a list of task ids')
            t["needs"] = []
        errors.extend(f"{name}: needs unknown task {n}" for n in t["needs"] if n not in tasks)
    if errors:
        return errors, warnings

    by_id = {t["id"]: t for t in d["tasks"]}
    # Remove tasks whose needs are all resolved until none are left; leftovers form a loop.
    left = dict(by_id)
    while True:
        ready = [i for i, t in left.items() if not any(n in left for n in t["needs"])]
        if not ready:
            break
        for i in ready:
            del left[i]
    if left:
        errors.append("tasks wait on each other in a loop, look at: " + ", ".join(left))

    for t in d["tasks"]:
        open_needs = [n for n in t["needs"] if by_id[n]["status"] != "done"]
        if t["status"] == "done" and open_needs:
            warnings.append(f"task {t['id']} is done but needs {', '.join(open_needs)}, which is not")
        for n in t["needs"]:
            if by_id[n]["due"] > t["due"]:
                warnings.append(f"task {t['id']} is due before {n}, which it needs")
    return errors, warnings


def layout(d):
    """Give every phase, package and chip a position. Returns canvas size and edges."""
    col = {p["id"]: i for i, p in enumerate(d["phases"])}
    phase_w = NODE_W + 2 * PAD
    left = MARGIN + GUTTER // 2  # room for arrows that enter the first phase from the left
    bottoms = [MARGIN + HEAD] * len(col)
    for p in d["packages"]:
        p["kind"] = p.get("kind", "work")
        p["col"] = c = col[p["phase"]]
        p["x"] = left + c * (phase_w + GUTTER) + PAD
        p["y"] = bottoms[c]
        p["lines"] = textwrap.wrap(f"{p['id']} {p['name']}", 25)
        cx, cy = 12, 14 + LINE * len(p["lines"]) + 6
        p["chips"] = []
        for t in (t for t in d["tasks"] if t["package"] == p["id"]):
            w = 14 + 8 * len(t["id"])
            if cx > 12 and cx + w > NODE_W - 12:
                cx, cy = 12, cy + CHIP_H + CHIP_GAP
            p["chips"].append((t, p["x"] + cx, p["y"] + cy, w))
            cx += w + CHIP_GAP
        p["h"] = cy + CHIP_H + 14
        bottoms[c] += p["h"] + GAP
    phase_h = max(bottoms) - GAP + PAD - MARGIN
    for p in d["phases"]:
        p["x"] = left + col[p["id"]] * (phase_w + GUTTER)
    edges = route(d, left, phase_w, MARGIN + phase_h)
    height = MARGIN * 2 + phase_h + TRACK * (1 + sum(e["low"] for e in edges))
    return left * 2 + len(col) * (phase_w + GUTTER) - GUTTER, height, phase_w, phase_h, edges


def route(d, left, phase_w, floor):
    """One right-angled arrow per pair of packages that depend on each other."""
    pkg = {p["id"]: p for p in d["packages"]}
    by_id = {t["id"]: t for t in d["tasks"]}
    pairs = {}
    for t in d["tasks"]:
        for n in t["needs"]:
            if by_id[n]["package"] != t["package"]:
                pairs.setdefault((by_id[n]["package"], t["package"]), []).append((n, t["id"]))
    edges = []
    for (a, b), links in pairs.items():
        a, b = pkg[a], pkg[b]
        stacked = a["col"] == b["col"] and b["y"] == a["y"] + a["h"] + GAP
        same = a["col"] == b["col"]
        edges.append({
            "a": a, "b": b, "links": links, "stacked": stacked, "same": same,
            "low": not same and b["col"] != a["col"] + 1,
            "held": any(by_id[t]["status"] == "blocked" and by_id[n]["status"] != "done" for n, t in links),
        })

    # Spread arrow ends along the box sides so they do not share a point.
    side = [e for e in edges if not e["stacked"]]
    for p in d["packages"]:
        ends = [(e, "y1", e["b"]) for e in side if e["a"] is p] + [(e, "y2", e["a"]) for e in side if e["b"] is p and e["same"]]
        ins = [(e, "y2", e["a"]) for e in side if e["b"] is p and not e["same"]]
        for group, shift in ((ends, -4), (ins, 4)):
            group.sort(key=lambda g: (g[0]["low"], g[2]["y"], g[2]["col"]))
            for i, (e, key, _) in enumerate(group, 1):
                e[key] = p["y"] + p["h"] * i / (len(group) + 1) + shift

    # Every vertical run gets its own track in the gutter it passes through.
    low = [e for e in edges if e["low"]]
    for i, e in enumerate(low, 1):
        e["floor"] = floor + TRACK * i
    gutters = {}
    for e in side:
        end = e["floor"] if e["low"] else e["y2"]
        gutters.setdefault(e["a"]["col"], []).append((e, "x1", e["y1"], end))
        if e["low"]:
            gutters.setdefault(e["b"]["col"] - 1, []).append((e, "x2", e["floor"], e["y2"]))
    for g, runs in gutters.items():
        # Ordering by direction keeps neighbouring arrows from crossing.
        runs.sort(key=lambda r: -r[2] if r[3] > r[2] else r[2])
        start = left + g * (phase_w + GUTTER) + phase_w
        lo, width = (MARGIN, GUTTER // 2) if g < 0 else (start, GUTTER)
        for i, (e, key, _, _) in enumerate(runs, 1):
            e[key] = lo + width * i / (len(runs) + 1)

    for e in edges:
        a, b = e["a"], e["b"]
        right = a["x"] + NODE_W
        if e["stacked"]:
            x = a["x"] + NODE_W / 2
            pts = [(x, a["y"] + a["h"]), (x, b["y"])]
        elif e["low"]:
            pts = [(right, e["y1"]), (e["x1"], e["y1"]), (e["x1"], e["floor"]),
                   (e["x2"], e["floor"]), (e["x2"], e["y2"]), (b["x"], e["y2"])]
        else:
            pts = [(right, e["y1"]), (e["x1"], e["y1"]), (e["x1"], e["y2"]),
                   (right if e["same"] else b["x"], e["y2"])]
        e["d"] = "M" + " L".join(f"{x:g} {y:g}" for x, y in ((round(x, 1), round(y, 1)) for x, y in pts))
    return edges


def draw(d):
    w, h, phase_w, phase_h, edges = layout(d)
    out = [f'<svg class="pm-map" viewBox="0 0 {w} {h}" style="min-width:{round(w * .8)}px" role="group" aria-label="Project map">',
           "<defs>"]
    for name in ("flow", "held", "on"):
        out.append(f'<marker id="pm-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'markerUnits="userSpaceOnUse" orient="auto"><path class="mk-{name}" d="M0 0L10 5L0 10z"/></marker>')
    out.append("</defs>")
    for p in d["phases"]:
        out.append(f'<g class="phase"><rect x="{p["x"]}" y="{MARGIN}" width="{phase_w}" height="{phase_h}" rx="8"/>'
                   f'<text x="{p["x"] + PAD}" y="{MARGIN + 25}">{esc(p["name"])}</text></g>')
    for e in edges:
        links = " ".join(f"{n}&gt;{t}" for n, t in e["links"])
        out.append(f'<path class="edge{" held" if e["held"] else ""}" data-links="{links}" d="{e["d"]}"/>')
    for p in d["packages"]:
        x, y = p["x"], p["y"]
        n = len(p["chips"])
        label = f'{p["id"]} {p["name"]}, {KINDS[p["kind"]]}, {n} task{"" if n == 1 else "s"}. Show only these tasks'
        out.append(f'<g class="node k-{p["kind"]}"><g class="box" data-p="{p["id"]}" role="button" tabindex="0" '
                   f'aria-pressed="false" aria-label="{esc(label)}">'
                   f'<rect class="shape" x="{x}" y="{y}" width="{NODE_W}" height="{p["h"]}" rx="{0 if p["kind"] == "external" else 12}"/>')
        if p["kind"] == "milestone":
            out.append(f'<rect class="inner" x="{x + 4}" y="{y + 4}" width="{NODE_W - 8}" height="{p["h"] - 8}" rx="9"/>')
        spans = "".join(f'<tspan x="{x + 12}" y="{y + 26 + LINE * i}">{esc(line)}</tspan>' for i, line in enumerate(p["lines"]))
        out.append(f'<text class="name">{spans}</text></g>')
        for t, cx, cy, cw in p["chips"]:
            label = f'{t["id"]} {t["title"]}, {STATUS[t["status"]]}, {t["owner"]}'
            out.append(f'<g class="chip s-{t["status"]}" data-t="{t["id"]}" role="button" tabindex="0" aria-label="{esc(label)}" '
                       f'transform="translate({cx} {cy})"><title>{esc(label)}</title><rect width="{cw}" height="{CHIP_H}" rx="4"/>'
                       f'<text x="{cw / 2:g}" y="16.5">{esc(t["id"])}</text><circle class="late-dot" cx="{cw - 1}" cy="1" r="5"/></g>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out)


def buttons(field, options, label):
    items = "".join(
        f'<button type="button" class="fb{" s-" + k if field == "status" else ""}" data-f="{field}" data-v="{esc(k)}" '
        f'aria-pressed="false">{esc(v)}</button>' for k, v in options)
    return f'<div class="fgroup" role="group" aria-label="{label}"><span class="lbl" aria-hidden="true">{label}</span>{items}</div>'


def page(d):
    svg = draw(d)
    tasks, total = d["tasks"], len(d["tasks"])
    pkg = {p["id"]: p for p in d["packages"]}
    counts = {s: sum(t["status"] == s for t in tasks) for s in STATUS}
    order = ("done", "doing", "blocked", "todo")
    bar = "".join(f'<i class="s-{s}" style="flex:{counts[s]}"></i>' for s in order if counts[s])
    tally = "".join(f'<li><span class="sw s-{s}"></span><b>{counts[s]}</b> {STATUS[s].lower()}</li>' for s in order)
    owners = [(o, o) for o in dict.fromkeys(t["owner"] for t in tasks)]
    rank = {k: i for i, k in enumerate(PRIORITY)}
    status_rank = {"blocked": 0, "doing": 1, "todo": 2, "done": 3}
    rows = "\n".join(
        f'<tr id="task-{t["id"]}" data-t="{t["id"]}">'
        f'<td data-s="{i}"><button type="button" class="id s-{t["status"]}">{esc(t["id"])}</button></td>'
        f'<td data-s="{esc(t["title"].lower())}">{esc(t["title"])}<span class="sub">{esc(pkg[t["package"]]["name"])}</span></td>'
        f'<td data-s="{esc(t["owner"].lower())}">{esc(t["owner"])}</td>'
        f'<td data-s="{t["due"]}"><time datetime="{t["due"]}">{t["due"]}</time><span class="late-tag">Late</span></td>'
        f'<td data-s="{status_rank[t["status"]]}">{STATUS[t["status"]]}</td>'
        f'<td data-s="{rank[t["priority"]]}">{PRIORITY[t["priority"]]}</td></tr>' for i, t in enumerate(tasks))
    heads = "".join(
        f'<th scope="col"{" aria-sort=" + chr(34) + "ascending" + chr(34) if not i else ""}><button type="button" class="sort">{h}</button></th>'
        for i, h in enumerate(("ID", "Task", "Owner", "Due", "Status", "Priority")))
    data = json.dumps({
        "status": STATUS, "priority": PRIORITY,
        "packages": {p["id"]: p["name"] for p in d["packages"]},
        "tasks": [{k: t[k] for k in ("id", "package", "title", "owner", "due", "status", "priority", "needs")}
                  | {"notes": t.get("notes", "")} for t in tasks],
    }, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("{%", "\\u007b%")
    return f"""---
# Generated by scripts/build-project-map.py from _data/project-map.json. Edit the data, not this file.
layout: default
title: {json.dumps(d["title"], ensure_ascii=False)}
description: {json.dumps(d["summary"], ensure_ascii=False)}
permalink: /project-map/
sitemap: false
---
<link rel="stylesheet" href="{{{{ '/assets/css/project-map.css' | relative_url }}}}">
{{% raw %}}
<div class="pm">
<header class="pm-head">
<h1>{esc(d["title"])}</h1>
<p>{esc(d["summary"])}</p>
<div class="bar" aria-hidden="true">{bar}</div>
<ul class="tally"><li><b>{total}</b> tasks</li>{tally}<li id="pm-late" hidden></li></ul>
</header>
<div class="filters" role="group" aria-label="Filter tasks in the map and the list">
{buttons("status", STATUS.items(), "Status")}
{buttons("priority", PRIORITY.items(), "Priority")}
{buttons("owner", owners, "Owner")}
<div class="fgroup"><button type="button" class="fb" data-f="late" data-v="yes" aria-pressed="false">Late only</button></div>
<p class="fcount"><span id="pm-count" aria-live="polite">{total} tasks</span> <button type="button" id="pm-clear" hidden>Clear filters</button></p>
</div>
<div class="map-scroll" tabindex="0" role="region" aria-label="Project map, scrolls sideways">
{svg}
</div>
<ul class="legend">
<li><span class="key work"></span>Work package</li>
<li><span class="key external"></span>Outside party</li>
<li><span class="key milestone"></span>Milestone</li>
<li><span class="line"></span>Needed by</li>
<li><span class="line held"></span>Holding up a blocked task</li>
<li><span class="dot"></span>Past its due date</li>
</ul>
<div class="table-scroll">
<table>
<caption>All tasks</caption>
<thead><tr>{heads}</tr></thead>
<tbody>
{rows}
</tbody>
</table>
</div>
<p id="pm-none" hidden>No tasks match these filters.</p>
<aside id="pm-panel" aria-labelledby="pm-title" tabindex="-1" hidden></aside>
</div>
<script type="application/json" id="pm-data">{data}</script>
{{% endraw %}}
<script src="{{{{ '/assets/js/project-map.js' | relative_url }}}}"></script>
"""


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_data/project-map.json"
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "project-map/index.html"
    try:
        d = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"Cannot read {src}: {e}")
    errors, warnings = validate(d)
    for w in warnings:
        print("Warning:", w, file=sys.stderr)
    if errors:
        sys.exit("Not built. Fix these in the data file:\n  " + "\n  ".join(errors))
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(page(d), encoding="utf-8")
    print(f"Wrote {dst} ({len(d['tasks'])} tasks)")


if __name__ == "__main__":
    main()
