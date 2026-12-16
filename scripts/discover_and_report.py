"""Run BigQuery discovery and produce a local, self-contained audit report."""

# ruff: noqa: E501 - embedded HTML, CSS and JavaScript.
from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
from collections import Counter, defaultdict, deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import mean
from time import perf_counter
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = ROOT / "data" / "normalized" / "bigquery"
REPORTS = ROOT / "reports" / "bigquery"


def folders(path: Path) -> set[Path]:
    return {p for p in path.iterdir() if p.is_dir()} if path.exists() else set()


def run_stage(script: str, *args: str) -> float:
    start = perf_counter()
    # Fixed local scripts, invoked using this environment's interpreter.
    subprocess.run(  # noqa: S603
        [sys.executable, "-u", str(ROOT / "scripts" / script), *args],
        cwd=ROOT,
        check=True,
    )
    return round(perf_counter() - start, 3)


def new_folder(parent: Path, previous: set[Path]) -> Path:
    created = folders(parent) - previous
    if len(created) != 1:
        raise RuntimeError(f"Expected exactly one new run in {parent}; got {len(created)}")
    return created.pop()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_data(snapshot: Path, lineage: dict) -> dict:
    assets = []
    structural = 0
    scopes = []
    for path in sorted(snapshot.glob("*.json")):
        data = read_json(path)
        if "assets" not in data:
            continue
        assets.extend(data["assets"])
        structural += len(data.get("relationships", []))
        scopes.extend(data.get("scopes", []))
    if not assets:
        raise ValueError("No assets in inventory")
    counts = Counter(a["asset_type"] for a in assets)
    nodes = {
        str(a["asset_id"]): {
            "id": str(a["asset_id"]),
            "name": a["native_id"],
            "kind": a["asset_type"],
        }
        for a in assets
        if a["asset_type"] in {"table", "view"}
    }
    by_name = {n["name"]: n["id"] for n in nodes.values()}
    links = set()
    for rel in lineage["relationships"]:
        a, b = str(rel["source_id"]), str(rel["target_id"])
        if a not in nodes or b not in nodes:
            raise ValueError("Lineage edge outside report catalog")
        links.add((a, b))
    missing = []
    system = []
    for issue in lineage["unresolved"]:
        source, target = issue["source"], issue["target"]
        kind = "system" if source.endswith(".__TABLES__") else "unresolved"
        (system if kind == "system" else missing).append(issue)
        if target not in by_name:
            raise ValueError("Unresolved reference target absent from catalog")
        key = f"{kind}:{source}"
        nodes[key] = {"id": key, "name": source, "kind": kind}
        links.add((key, by_name[target]))
    return {
        "nodes": list(nodes.values()),
        "links": sorted(links),
        "counts": dict(counts),
        "total": len(assets),
        "structural": structural,
        "projects": sorted({a["instance"] for a in assets}),
        "raw_status": lineage["status"],
        "scopes": scopes,
        "system": system,
        "missing": missing,
        "errors": lineage["errors"],
        "resolved": len(lineage["relationships"]),
        "views": lineage["views_analyzed"],
        "views_detected": lineage["views_detected"],
    }


def utc_time(value: str | None) -> datetime | None:
    if not value:
        return None
    t = datetime.fromisoformat(value)
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def summarize_workload(payload: dict, data: dict) -> dict:
    # Keep one record per BigQuery job, including location.
    jobs = list(
        {(j["project"], j.get("location"), j["job_id"]): j for j in payload["jobs"]}.values()
    )
    projects = sorted({s["project"] for s in payload["scopes"]} | {j["project"] for j in jobs})
    catalog = {n["name"] for n in data["nodes"] if n["kind"] in {"table", "view"}}
    start = utc_time(payload["window_start"])
    end = utc_time(payload["window_end"])
    if start is None or end is None or end < start:
        raise ValueError("Invalid job-history window")
    window_days = (end.date() - start.date()).days + 1

    def summary(rows: list) -> dict:
        parent_ids = {
            (j["project"], j.get("location"), j["parent_job_id"])
            for j in rows
            if j.get("parent_job_id")
        }
        leaves = [
            j
            for j in rows
            if j.get("statement_type") != "SCRIPT"
            and (j["project"], j.get("location"), j["job_id"]) not in parent_ids
        ]
        leaf_keys = {(j["project"], j.get("location"), j["job_id"]) for j in leaves}
        durations = [j["duration_seconds"] for j in leaves if j.get("duration_seconds") is not None]
        failed = [j for j in rows if j.get("outcome") == "FAILED"]
        no_error = sum(j.get("outcome") == "DONE_NO_ERROR_REPORTED" for j in rows)
        daily = defaultdict(lambda: {"jobs": 0, "failed": 0})
        hourly = [0] * 24
        reads = defaultdict(lambda: {"reads": 0, "last": ""})
        for j in rows:
            created = utc_time(j.get("created_at"))
            if created:
                day = created.date().isoformat()
                daily[day]["jobs"] += 1
                daily[day]["failed"] += j.get("outcome") == "FAILED"
                hourly[created.hour] += 1
            if j.get("outcome") != "DONE_NO_ERROR_REPORTED":
                continue
            if (j["project"], j.get("location"), j["job_id"]) not in leaf_keys:
                continue
            for name in set(j.get("source_tables") or []):
                if name in catalog:
                    reads[name]["reads"] += 1
                    if created and created.isoformat() > reads[name]["last"]:
                        reads[name]["last"] = created.isoformat()

        def metric(name: str) -> dict:
            vals = [j[name] for j in leaves if j.get(name) is not None]
            return {
                "value": sum(vals) if vals else None,
                "coverage": len(vals),
                "eligible": len(leaves),
            }

        def detail(j: dict) -> dict:
            return {
                k: j.get(k)
                for k in (
                    "project",
                    "job_id",
                    "created_at",
                    "job_type",
                    "statement_type",
                    "duration_seconds",
                    "error_reason",
                )
            }

        return {
            "total": len(rows),
            "failed": len(failed),
            "done_no_error": no_error,
            "other": len(rows) - len(failed) - no_error,
            "duration_count": len(durations),
            "mean_seconds": mean(durations) if durations else None,
            "parent_excluded": len(rows) - len(leaves),
            "processed": metric("bytes_processed"),
            "billed": metric("bytes_billed"),
            "slots": metric("slot_millis"),
            "source_available": sum(j.get("source_tables") is not None for j in rows),
            "daily": [
                {
                    "date": (start.date() + timedelta(days=i)).isoformat(),
                    **daily[(start.date() + timedelta(days=i)).isoformat()],
                }
                for i in range(window_days)
            ],
            "hourly": hourly,
            "failures": [
                detail(j)
                for j in sorted(failed, key=lambda x: x.get("created_at") or "", reverse=True)[:30]
            ],
            "slow": [
                detail(j)
                for j in sorted(
                    (j for j in leaves if j.get("duration_seconds") is not None),
                    key=lambda x: x["duration_seconds"],
                    reverse=True,
                )[:10]
            ],
            "reads": [
                {"name": name, **stats}
                for name, stats in sorted(
                    reads.items(), key=lambda pair: (-pair[1]["reads"], pair[0])
                )
            ],
        }

    return {
        "window_start": payload["window_start"],
        "window_end": payload["window_end"],
        "scopes": payload["scopes"],
        "historical_collection_seconds": payload.get("duration_seconds"),
        "all": summary(jobs),
        "projects": {p: summary([j for j in jobs if j["project"] == p]) for p in projects},
    }


COLORS = {
    "table": ("#e5eaf1", "#7890aa"),
    "view": ("#e0f2f1", "#14867c"),
    "system": ("#fff2d6", "#b7791f"),
    "unresolved": ("#ffe4e6", "#be123c"),
}


def positions(data: dict) -> tuple[dict, list, int, int]:
    nodes = {n["id"]: n for n in data["nodes"]}
    outgoing = defaultdict(list)
    indegree = {key: 0 for key in nodes}
    levels = dict.fromkeys(nodes, 0)
    for a, b in data["links"]:
        outgoing[a].append(b)
        indegree[b] += 1
    queue = deque(sorted(k for k in nodes if indegree[k] == 0))
    while queue:
        a = queue.popleft()
        for b in outgoing[a]:
            levels[b] = max(levels[b], levels[a] + 1)
            indegree[b] -= 1
            if indegree[b] == 0:
                queue.append(b)
    cyclic = [k for k in nodes if indegree[k] > 0]
    cycle_level = max(levels.values(), default=0) + 1
    for key in cyclic:
        levels[key] = cycle_level
    connected = {key for edge in data["links"] for key in edge}
    groups = defaultdict(list)
    for key in connected:
        groups[levels[key]].append(key)
    coords = {}
    tallest = max((len(ids) for ids in groups.values()), default=0)
    # Centre shorter ranks against the tallest rank rather than top-aligning them.
    for level, ids in groups.items():
        ordered = sorted(ids, key=lambda k: nodes[k]["name"])
        for i, key in enumerate(ordered):
            coords[key] = (28 + level * 300, 58 + (tallest - len(ids)) * 29 + i * 58)
    width = max((x for x, _ in coords.values()), default=0) + 270
    width = max(width, 660)
    isolated = sorted(set(nodes) - connected, key=lambda k: nodes[k]["name"])
    columns = max(2, (width - 28) // 250)
    base = 58 + tallest * 58 + (45 if tallest else 0)
    for i, key in enumerate(isolated):
        coords[key] = (28 + (i % columns) * 250, base + (i // columns) * 58)
    height = max((y for _, y in coords.values()), default=0) + 70
    return coords, cyclic, width, max(height, 180)


def short(name: str, limit: int = 34) -> str:
    return name if len(name) <= limit else name[: limit - 1] + "…"


def route(a: tuple, b: tuple) -> list:
    x1, y1 = a[0] + 230, a[1] + 22
    x2, y2 = b[0], b[1] + 22
    mid = (x1 + x2) // 2
    return [(x1, y1), (mid, y1), (mid, y2), (x2, y2)]


def make_svg(data: dict, coords: dict, width: int, height: int) -> str:
    e = html.escape
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="BigQuery lineage">',
        '<defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" '
        'refY="3" orient="auto"><path d="M0 0L6 3L0 6Z" fill="#7890aa"/></marker></defs>',
        f'<rect width="{width}" height="{height}" fill="#f8fafc"/>',
        '<text x="28" y="30" fill="#15243a" font-family="Arial" font-size="16" '
        'font-weight="bold">BigQuery • Data lineage</text>',
    ]
    for a, b in data["links"]:
        p = route(coords[a], coords[b])
        curve = f"M{p[0][0]},{p[0][1]} C{p[1][0]},{p[1][1]} {p[2][0]},{p[2][1]} {p[3][0]},{p[3][1]}"
        parts.append(
            f'<path class="edge" data-a="{e(a)}" data-b="{e(b)}" '
            f'd="{curve}" fill="none" stroke="#7890aa" stroke-opacity=".65" '
            'stroke-width="1.4" marker-end="url(#arrow)"/>'
        )
    connected = {key for edge in data["links"] for key in edge}
    isolated = [n for n in data["nodes"] if n["id"] not in connected]
    if isolated:
        y_label = min(coords[n["id"]][1] for n in isolated) - 13
        parts.append(
            f'<text class="isolated-label" x="28" y="{y_label}" fill="#475569" '
            'font-family="Arial" font-size="12" font-weight="bold">'
            "Objets sans flux détecté</text>"
        )
    for n in data["nodes"]:
        x, y = coords[n["id"]]
        fill, stroke = COLORS[n["kind"]]
        prefix, _, name = n["name"].rpartition(".")
        parts.append(
            f'<g class="node" data-id="{e(n["id"])}" tabindex="0" role="button" '
            f'aria-label="{e(n["name"])}" transform="translate({x} {y})">'
            f'<title>{e(n["name"])}</title><rect width="230" height="44" rx="7" '
            f'fill="{fill}" stroke="{stroke}"/>'
            f'<text x="10" y="18" font-family="Arial" font-size="12" font-weight="bold" '
            f'fill="#15243a">{e(short(name or n["name"]))}</text>'
            f'<text x="10" y="34" font-family="Arial" font-size="10" '
            f'fill="#475569">{e(short(prefix, 40))}</text></g>'
        )
    return "".join(parts) + "</svg>"


def make_png(data: dict, coords: dict, width: int, height: int, output: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    if width * height > 35_000_000:
        raise ValueError("Graph too large for PNG; use the SVG or restrict the scope")
    im = Image.new("RGB", (width, height), "#f8fafc")
    draw = ImageDraw.Draw(im)
    try:
        regular = ImageFont.truetype("arial.ttf", 10)
        bold = ImageFont.truetype("arialbd.ttf", 12)
    except OSError:
        regular = ImageFont.load_default(size=10)
        bold = ImageFont.load_default(size=12)
    draw.text((28, 17), "BigQuery - Data lineage", font=bold, fill="#15243a")
    for a, b in data["links"]:
        points = route(coords[a], coords[b])
        samples = []
        for i in range(41):
            t = i / 40
            u = 1 - t
            weights = (u**3, 3 * u * u * t, 3 * u * t * t, t**3)
            samples.append(
                tuple(
                    round(sum(w * p[j] for w, p in zip(weights, points, strict=True)))
                    for j in (0, 1)
                )
            )
        draw.line(samples, fill="#7890aa", width=1)
        x, y = points[-1]
        sign = 1 if x >= points[-2][0] else -1
        draw.polygon([(x, y), (x - 6 * sign, y - 3), (x - 6 * sign, y + 3)], fill="#7890aa")
    connected = {key for edge in data["links"] for key in edge}
    isolated = [n for n in data["nodes"] if n["id"] not in connected]
    if isolated:
        y_label = min(coords[n["id"]][1] for n in isolated) - 25
        draw.text((28, y_label), "Objets sans flux detecte", font=bold, fill="#475569")
    for n in data["nodes"]:
        x, y = coords[n["id"]]
        fill, stroke = COLORS[n["kind"]]
        draw.rounded_rectangle((x, y, x + 230, y + 44), radius=7, fill=fill, outline=stroke)
        prefix, _, name = n["name"].rpartition(".")
        draw.text((x + 10, y + 5), short(name or n["name"]), fill="#15243a", font=bold)
        draw.text((x + 10, y + 25), short(prefix, 40), fill="#475569", font=regular)
    im.save(output)


HTML = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport"
content="width=device-width, initial-scale=1"><title>Enterprise BI Discovery</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f1f5f9;color:#15243a;font:14px/1.5
system-ui,Arial,sans-serif}header{background:#15243a;color:white;padding:28px 5%}
h1{font-size:27px;margin:0}h2{font-size:17px;margin:0 0 12px}p{margin:7px 0}
main{max-width:1600px;margin:auto;padding:22px 4%}section{background:white;border:1px
solid #dbe3ec;border-radius:12px;padding:18px;margin-bottom:16px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
.kpi{border:1px solid #dbe3ec;border-radius:9px;padding:12px}.kpi b{display:block;
font-size:27px}.muted{color:#64748b}small{color:#64748b}a{color:#0e7490}
.controls{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
select,button{padding:9px;border:1px solid #cbd5e1;border-radius:6px;background:white;
color:#15243a;max-width:100%}button{cursor:pointer}select{flex:1;min-width:220px}
.graph{overflow:auto;background:white;max-height:82vh;background:#f8fafc;border:1px solid #dbe3ec}
.graph svg{display:block;width:100%;height:auto;min-width:540px;max-width:none}.node{cursor:pointer}.node.active rect{stroke:#0e7490;stroke-width:3}.node.dim,
.edge.dim{opacity:.13}.edge.active{stroke:#0e7490;stroke-width:2.6;stroke-opacity:1}
.details{display:grid;grid-template-columns:1fr 1fr;gap:14px;overflow-wrap:anywhere}
ul{padding-left:20px;margin-top:8px}table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:8px;border-bottom:1px solid #e2e8f0;vertical-align:top}
.warn{color:#92400e}.legend{display:flex;gap:16px;flex-wrap:wrap;margin:8px 0}
.legend span:before{content:"";display:inline-block;width:12px;height:12px;margin-right:5px;
border-radius:3px;background:var(--c)}@media(max-width:650px){.details{grid-template-columns:1fr}}

.workload-chart{width:100%;height:auto;display:block}.work-scroll{overflow:auto;max-height:340px}
.hours{display:grid;grid-template-columns:repeat(12,1fr);gap:4px;margin:12px 0}
.hours div{padding:7px 2px;text-align:center;border-radius:4px;font-size:12px;min-width:0}
@media(max-width:700px){.hours{grid-template-columns:repeat(6,1fr)}}
</style></head><body><header><h1>Enterprise BI Discovery</h1>
<p>BigQuery · Inventaire, analyse d’impact et supervision</p><p id="run"></p></header>
<main><section><h2>Vue d’ensemble</h2><div class="kpis" id="kpis"></div>
<p class="muted" id="coverage"></p></section>
<section><h2>Cartographie et analyse d’impact</h2><div class="controls">
<select id="pick" aria-label="Objet à analyser"></select><button id="reset">Réinitialiser</button><button id="zoomout" aria-label="Réduire le zoom">−</button><button id="zoomin" aria-label="Agrandir le zoom">+</button>
<a href="lineage.svg" download>SVG</a><a href="lineage.png" download>PNG</a></div>
<div class="legend"><span style="--c:#7890aa">Table</span><span style="--c:#14867c">Vue</span>
<span style="--c:#b7791f">Métadonnée système</span><span style="--c:#be123c">Non résolu</span></div>
<div class="graph">__SVG__</div><details><summary id="isolated-title">Objets sans flux détecté</summary><ul id="isolated"></ul></details><p id="selection" class="muted">Sélectionnez un objet.</p>
<div class="details"><div><h2>Dépendances amont</h2><ul id="up"></ul></div>
<div><h2>Impacts aval potentiels</h2><ul id="down"></ul></div></div></section>
<section id="workload"><div class="controls"><h2>Workload &amp; Performance Monitoring</h2>
<select id="work-project" aria-label="Projet pour l'historique"></select></div>
<p class="muted" id="work-window"></p><div class="kpis" id="work-kpis"></div>
<p class="muted" id="work-coverage"></p>
<h2 style="margin-top:22px">Activité quotidienne (UTC)</h2>
<svg id="daily-chart" class="workload-chart" viewBox="0 0 960 210" role="img" aria-label="Jobs par jour"></svg>
<div class="legend"><span style="--c:#14867c">Jobs sans échec déclaré ou autres états</span><span style="--c:#be123c">Échecs</span></div>
<h2 style="margin-top:22px">Horaires observés (UTC)</h2><p class="muted">Fréquence de création des jobs, et non planification configurée.</p>
<div id="work-hours" class="hours"></div>
<h2 style="margin-top:22px">Échecs récents (30 maximum)</h2>
<div class="work-scroll"><table><thead><tr><th>Date UTC</th><th>Projet</th><th>Job</th><th>Motif</th></tr></thead><tbody id="work-failures"></tbody></table></div>
<h2 style="margin-top:22px">10 jobs les plus longs (hors parents)</h2>
<div class="work-scroll"><table><thead><tr><th>Date UTC</th><th>Projet</th><th>Type</th><th>Durée</th></tr></thead><tbody id="work-slow"></tbody></table></div>
<h2 style="margin-top:22px">Objets du catalogue référencés par les jobs</h2>
<p class="muted">Références disponibles sur jobs terminés sans erreur déclarée, hors parents. Une référence n'est pas une preuve de lecture physique ni d'utilisation métier.</p>
<div class="work-scroll"><table><thead><tr><th>Objet</th><th>Jobs référençants</th><th>Dernière référence UTC</th></tr></thead><tbody id="work-reads"></tbody></table></div>
</section>
<section><h2>Journal de l’exécution</h2><table><thead><tr><th>Étape</th><th>Durée</th>
<th>Statut</th></tr></thead><tbody id="stages"></tbody></table><p id="timing"></p></section>
<section><h2>Points de vigilance</h2><ul id="issues"></ul><p class="muted">
Les flux sont inférés à partir des définitions SQL. Un impact potentiel n’est pas une preuve
d’incident. Les colonnes et rapports BI ne sont pas représentés dans ce graphe.</p></section>
</main><script type="application/json" id="data">__DATA__</script>
<script>
const d=JSON.parse(document.getElementById('data').textContent);
const $=id=>document.getElementById(id);
const put=(el,text)=>el.textContent=text;
const add=(el,tag,text)=>{const a=document.createElement(tag);put(a,text);el.append(a);return a};
const names=new Map(d.nodes.map(n=>[n.id,n.name]));
const out=new Map(), incoming=new Map();
for(const [a,b] of d.links){if(!out.has(a))out.set(a,[]);out.get(a).push(b);
if(!incoming.has(b))incoming.set(b,[]);incoming.get(b).push(a)}
put($('run'),d.date+' · '+d.run_id);
for(const [label,value] of [['Projets',d.projects.length],['Objets',d.total],
['Tables',d.counts.table||0],['Vues',d.counts.view||0],['Colonnes',d.counts.column||0],
['Flux résolus',d.resolved],['Sources système',d.system.length],
['Non résolus',d.missing.length],['Erreurs SQL',d.errors.length]]){
const c=add($('kpis'),'div','');c.className='kpi';add(c,'small',label);add(c,'b',value)}
put($('coverage'),'Catalogue : '+d.structural+' relations structurelles · Vues analysées : '
+d.views+'/'+d.views_detected+' · Statut lineage original : '+d.raw_status);
const pick=$('pick');add(pick,'option','Tous les objets reliés').value='';
for(const n of [...d.nodes].sort((a,b)=>a.name.localeCompare(b.name))){
add(pick,'option',n.name).value=n.id}
function walk(index,start){const seen=new Set([start]),q=[start];
for(let i=0;i<q.length;i++)for(const n of index.get(q[i])||[])if(!seen.has(n)){seen.add(n);q.push(n)}
seen.delete(start);return seen}
function list(el,set,direct){el.replaceChildren();if(!set.size)add(el,'li','Aucun');
for(const id of [...set].sort((a,b)=>names.get(a).localeCompare(names.get(b))))
add(el,'li',names.get(id)+(direct.has(id)?' · direct':' · indirect'))}
const svg=document.querySelector('.graph svg');
const graphNodes=[...svg.querySelectorAll('.node')];
const graphEdges=[...svg.querySelectorAll('.edge')];
const connected=new Set(d.links.flat());
const isolates=d.nodes.filter(n=>!connected.has(n.id));
put($('isolated-title'),isolates.length+' objets sans flux SQL détecté');
for(const n of isolates){
const li=add($('isolated'),'li','');
const btn=add(li,'button',n.name);btn.onclick=()=>select(n.id)}
const label=svg.querySelector('.isolated-label');if(label)label.style.display='none';
let zoom=1, baseWidth=660;
function fitZoom(){svg.style.width=(zoom*100)+'%';svg.style.minWidth=(Math.min(540,baseWidth)*zoom)+'px'}
$('zoomin').onclick=()=>{zoom=Math.min(3,zoom*1.25);fitZoom()};
$('zoomout').onclick=()=>{zoom=Math.max(.65,zoom/1.25);fitZoom()};
function layout(visible){
const edges=d.links.filter(([a,b])=>visible.has(a)&&visible.has(b));
const incomingCount=new Map([...visible].map(id=>[id,0]));
const level=new Map([...visible].map(id=>[id,0]));
for(const [a,b] of edges)incomingCount.set(b,incomingCount.get(b)+1);
const q=[...visible].filter(id=>incomingCount.get(id)===0);
for(let i=0;i<q.length;i++){const a=q[i];for(const b of out.get(a)||[]){
if(!visible.has(b))continue;
level.set(b,Math.max(level.get(b),level.get(a)+1));
incomingCount.set(b,incomingCount.get(b)-1);if(incomingCount.get(b)===0)q.push(b)}}
const maxLevel=Math.max(0,...level.values());
for(const [id,count] of incomingCount)if(count>0)level.set(id,maxLevel+1);
const groups=new Map();
for(const id of visible){const r=level.get(id);if(!groups.has(r))groups.set(r,[]);groups.get(r).push(id)}
for(const ids of groups.values())ids.sort((a,b)=>names.get(a).localeCompare(names.get(b)));
const tallest=Math.max(1,...[...groups.values()].map(ids=>ids.length));
const coords=new Map();
for(const [r,ids] of groups)ids.forEach((id,i)=>coords.set(id,[28+r*300,58+(tallest-ids.length)*29+i*58]));
const width=Math.max(660,...[...coords.values()].map(([x])=>x+270));
const height=Math.max(160,...[...coords.values()].map(([,y])=>y+70));
baseWidth=width;svg.setAttribute('viewBox','0 0 '+width+' '+height);
svg.setAttribute('width',width);svg.setAttribute('height',height);
const bg=svg.querySelector('rect');bg.setAttribute('width',width);bg.setAttribute('height',height);
for(const n of graphNodes){const p=coords.get(n.dataset.id);n.style.display=p?'':'none';
if(p)n.setAttribute('transform','translate('+p.join(' ')+')')}
for(const e of graphEdges){const a=coords.get(e.dataset.a),b=coords.get(e.dataset.b);
e.style.display=a&&b?'':'none';if(!a||!b)continue;
const x1=a[0]+230,y1=a[1]+22,x2=b[0],y2=b[1]+22,mid=(x1+x2)/2;
e.setAttribute('d','M'+x1+','+y1+' C'+mid+','+y1+' '+mid+','+y2+' '+x2+','+y2)}
fitZoom()
}
function select(id){pick.value=id;const up=walk(incoming,id),down=walk(out,id);
const visible=id?new Set([id,...up,...down]):new Set(connected.size?connected:[]);
if(!id&&!visible.size)for(const n of d.nodes)visible.add(n.id);
zoom=1;layout(visible);
for(const n of graphNodes)n.classList.toggle('active',n.dataset.id===id);
for(const edge of graphEdges)edge.classList.toggle('active',!!id&&visible.has(edge.dataset.a)&&visible.has(edge.dataset.b));
put($('selection'),id?names.get(id)+' · '+up.size+' dépendances amont · '+down.size+
' impacts aval potentiels':'Vue générale : '+visible.size+' objets affichés. Sélectionnez un objet pour isoler son lineage.');
list($('up'),up,new Set(incoming.get(id)||[]));list($('down'),down,new Set(out.get(id)||[]));
document.querySelector('.graph').scrollTo(0,0)}
pick.addEventListener('change',()=>select(pick.value));$('reset').onclick=()=>select('');
for(const n of document.querySelectorAll('.node')){n.onclick=()=>select(n.dataset.id);
n.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(n.dataset.id)}}}
for(const s of d.stages){const tr=add($('stages'),'tr','');add(tr,'td',s.name);
add(tr,'td',s.seconds===null?'Non mesurée':s.seconds.toFixed(3)+' s');add(tr,'td',s.status)}
put($('timing'),d.elapsed===null?'Rapport régénéré depuis un snapshot existant.':
'Temps mesuré jusqu’aux exports graphiques (hors écriture HTML finale) : '+d.elapsed.toFixed(3)+' s');
for(const x of d.system)add($('issues'),'li','Référence système historique : '+x.source+' → '+x.target);
for(const x of d.missing)add($('issues'),'li','Non résolu : '+x.source+' → '+x.target);
for(const x of d.errors)add($('issues'),'li','Erreur : '+x.view+' ('+x.error_type+')');
if(d.cyclic.length)add($('issues'),'li','Cycle ou descendants de cycle détectés : '+d.cyclic.length);
if(!$('issues').children.length)add($('issues'),'li','Aucun signal détecté dans le périmètre analysé.');
select('');
if(d.workload){
const w=d.workload, project=$('work-project');
const number=new Intl.NumberFormat('fr-FR',{maximumFractionDigits:2});
const fmt=v=>v===null||v===undefined?'N/D':number.format(v);
const rate=(a,b)=>b?fmt(a*100/b)+' %':'N/D';
const gb=m=>m.value===null?'N/D':fmt(m.value/1e9)+' Go';
const option=add(project,'option','Tous les projets');option.value='';
for(const name of Object.keys(w.projects)){add(project,'option',name).value=name}
function table(id,rows,empty,colspan){
const el=$(id);el.replaceChildren();
if(!rows.length){const td=add(add(el,'tr',''),'td',empty);td.colSpan=colspan}
for(const row of rows){const tr=add(el,'tr','');for(const v of row)add(tr,'td',v??'N/D')}
}
function drawDaily(rows){
const svg=$('daily-chart');svg.replaceChildren();
const el=(tag,attrs,text)=>{const a=document.createElementNS('http://www.w3.org/2000/svg',tag);
for(const [k,v] of Object.entries(attrs))a.setAttribute(k,v);if(text!==undefined)a.textContent=text;svg.append(a);return a};
const max=Math.max(1,...rows.map(r=>r.jobs)), x0=45, y0=170, width=900, height=145;
for(let i=0;i<=4;i++){const y=y0-i*height/4;el('line',{x1:x0,y1:y,x2:945,y2:y,stroke:'#e2e8f0'});
el('text',{x:38,y:y+4,'text-anchor':'end',fill:'#64748b','font-size':10},fmt(i*max/4))}
const step=width/Math.max(1,rows.length);
rows.forEach((r,i)=>{
const x=x0+i*step, good=(r.jobs-r.failed)*height/max,bad=r.failed*height/max;
const rect=el('rect',{x:x+1,y:y0-good,width:Math.max(1,step-2),height:good,fill:'#14867c'});
const fail=el('rect',{x:x+1,y:y0-good-bad,width:Math.max(1,step-2),height:bad,fill:'#be123c'});
for(const a of [rect,fail]){const title=document.createElementNS('http://www.w3.org/2000/svg','title');title.textContent=r.date+' : '+r.jobs+' jobs, '+r.failed+' échec(s)';a.append(title)}
if(i===0||i===rows.length-1||i%Math.max(1,Math.ceil(rows.length/6))===0)
el('text',{x:x+step/2,y:190,'text-anchor':'middle',fill:'#475569','font-size':10},r.date.slice(5))}
)}
function workload(){
const s=project.value?w.projects[project.value]:w.all;
const scopes=w.scopes.filter(x=>!project.value||x.project===project.value);
put($('work-window'),w.window_start.slice(0,10)+' → '+w.window_end.slice(0,10)+' · '+scopes.map(x=>x.project+': '+x.status).join(' · '));
const k=$('work-kpis');k.replaceChildren();
for(const [label,value] of [['Jobs collectés',fmt(s.total)],['Échecs',fmt(s.failed)],
['Taux d’échec observé',rate(s.failed,s.total)],['Durée moyenne hors parents',s.mean_seconds===null?'N/D':fmt(s.mean_seconds)+' s'],
['Volume traité hors parents',gb(s.processed)],['Volume facturé hors parents',gb(s.billed)]]){
const c=add(k,'div','');c.className='kpi';add(c,'small',label);add(c,'b',value)}
put($('work-coverage'),'Références disponibles : '+s.source_available+'/'+s.total+
' · Jobs hors parents avec durée : '+s.duration_count+' · Parents/SCRIPT exclus des volumes : '+s.parent_excluded+
' · Volumes renseignés : '+s.processed.coverage+'/'+s.processed.eligible+
' · Autres états : '+s.other);
drawDaily(s.daily);
const hours=$('work-hours');hours.replaceChildren();const peak=Math.max(1,...s.hourly);
s.hourly.forEach((count,i)=>{const c=add(hours,'div',String(i).padStart(2,'0')+'h');c.style.background=count?'rgba(20,134,124,'+(.10+.58*count/peak)+')':'#f1f5f9';add(c,'b',' '+count);c.title=count+' jobs créés'});
const date=x=>x?x.replace('T',' ').slice(0,16):'N/D';
table('work-failures',s.failures.map(j=>[date(j.created_at),j.project,j.job_id,j.error_reason]),'Aucun échec observé',4);
table('work-slow',s.slow.map(j=>[date(j.created_at),j.project,j.statement_type||j.job_type,fmt(j.duration_seconds)+' s']),'Aucune durée disponible',4);
table('work-reads',s.reads.map(j=>[j.name,fmt(j.reads),date(j.last)]),'Aucune référence catalogue disponible',3)
}
project.onchange=workload;workload()
}else{$('workload').style.display='none'}

</script></body></html>"""


def render(data: dict, output: Path) -> None:
    started = perf_counter()
    coords, cyclic, width, height = positions(data)
    data["cyclic"] = cyclic
    svg = make_svg(data, coords, width, height)
    output.mkdir(parents=True, exist_ok=False)
    (output / "lineage.svg").write_text(svg, encoding="utf-8")
    make_png(data, coords, width, height, output / "lineage.png")
    graph_seconds = round(perf_counter() - started, 3)
    data["stages"].append({"name": "Exports SVG / PNG", "seconds": graph_seconds, "status": "OK"})
    if data["elapsed"] is not None:
        data["elapsed"] = round(data["elapsed"] + graph_seconds, 3)
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    document = HTML.replace("__DATA__", payload).replace("__SVG__", svg, 1)
    (output / "analyse_impact.html").write_text(document, encoding="utf-8")
    (output / "execution.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="Reuse an existing inventory")
    parser.add_argument("--lineage", type=Path, help="Reuse an existing view_lineage.json")
    parser.add_argument("--jobs", type=Path, help="Reuse an existing jobs.json")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--limit", type=int, default=2000)
    args = parser.parse_args()
    if args.days < 1 or args.limit < 1:
        parser.error("Days and limit must be positive")
    if bool(args.snapshot) != bool(args.lineage):
        parser.error("--snapshot and --lineage must be used together")
    start = perf_counter()
    date = datetime.now().astimezone()
    run_id = date.strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6]
    if args.snapshot:
        snapshot = args.snapshot.resolve()
        lineage_path = args.lineage.resolve()
        durations = [None, None]
    else:
        previous = folders(SNAPSHOTS)
        inventory = run_stage("discover_bigquery.py")
        snapshot = new_folder(SNAPSHOTS, previous)
        previous = folders(snapshot / "lineage")
        lineage = run_stage("discover_bigquery_lineage.py", str(snapshot))
        lineage_path = new_folder(snapshot / "lineage", previous) / "view_lineage.json"
        durations = [inventory, lineage]
    if args.jobs:
        job_path = args.jobs.resolve()
        job_seconds = None
    else:
        job_root = ROOT / "data" / "normalized" / "bigquery_jobs"
        previous = folders(job_root)
        job_seconds = run_stage(
            "discover_bigquery_jobs.py", "--days", str(args.days), "--limit", str(args.limit)
        )
        job_path = new_folder(job_root, previous) / "jobs.json"
    data = load_data(snapshot, read_json(lineage_path))
    data["workload"] = summarize_workload(read_json(job_path), data)
    statuses = [str(x.get("status", "")).lower() for x in data["scopes"]]
    catalog_status = (
        "COMPLETE" if statuses and all(x == "complete" for x in statuses) else "À vérifier"
    )
    data.update(
        date=date.isoformat(timespec="seconds"),
        run_id=run_id,
        stages=[
            {"name": "Inventaire", "seconds": durations[0], "status": catalog_status},
            {"name": "Lineage SQL", "seconds": durations[1], "status": data["raw_status"]},
        ],
        elapsed=round(perf_counter() - start, 3) if not args.snapshot else None,
    )
    job_statuses = [x["status"] for x in data["workload"]["scopes"]]
    job_status = (
        "COMPLETE" if job_statuses and all(x == "COMPLETE" for x in job_statuses) else "PARTIAL"
    )
    data["stages"].append(
        {
            "name": "Historique jobs (archivé)" if args.jobs else "Historique jobs",
            "seconds": job_seconds,
            "status": job_status,
        }
    )
    output = REPORTS / run_id
    render(data, output)
    # Update latest only after all three deliverables were written successfully.
    latest = REPORTS / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    for filename in ("lineage.svg", "lineage.png", "execution.json", "analyse_impact.html"):
        temporary = latest / (filename + ".tmp")
        temporary.write_bytes((output / filename).read_bytes())
        temporary.replace(latest / filename)
    print(f"Rapport archive : {output}")
    print(f"Rapport courant : {latest / 'analyse_impact.html'}")
    print(f"Total mesure (exports inclus) : {perf_counter() - start:.3f} s")


if __name__ == "__main__":
    main()
