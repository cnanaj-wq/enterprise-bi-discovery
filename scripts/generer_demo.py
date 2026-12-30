"""Génère docs/donnees.js, les données de la démo web, à partir d'une collecte locale.

    uv run python scripts/generer_demo.py <dossier_inventaire> <jobs.json>

La collecte reste locale (voir .gitignore). Seuls sortent les noms déjà publics dans
docs/architecture/bigquery-lineage.svg, les liens entre objets et des totaux : ni nom de colonne,
ni identifiant de traitement, ni texte SQL. Le script s'arrête si un autre nom apparaît.
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent


def lire(chemin: Path) -> dict:
    return json.loads(chemin.read_text(encoding="utf-8"))


def main() -> None:
    inventaire, historique = Path(sys.argv[1]), lire(Path(sys.argv[2]))
    actifs = [a for f in sorted(inventaire.glob("*.json")) for a in lire(f)["assets"]]
    par_id = {a["asset_id"]: a["native_id"] for a in actifs}
    objets = {a["native_id"]: a for a in actifs if a["asset_type"] in {"table", "view"}}
    colonnes = Counter(
        a["native_id"].rsplit(".", 1)[0] for a in actifs if a["asset_type"] == "column"
    )
    lineage = lire(next(inventaire.glob("lineage/*/view_lineage.json")))
    liens = sorted(
        (par_id[r["source_id"]], par_id[r["target_id"]]) for r in lineage["relationships"]
    )
    systeme = {r["target"] for r in lineage["unresolved"]}

    svg = (RACINE / "docs/architecture/bigquery-lineage.svg").read_text(encoding="utf-8")
    publics = set(re.findall(r">([\w-]+\.\w+\.\w+)<", svg))
    if inconnus := set(objets) - publics:
        raise SystemExit(f"Noms absents du schéma public : {sorted(inconnus)}")

    lectures: Counter[str] = Counter()
    derniere: dict[str, str] = {}
    for job in historique["jobs"]:
        for nom in {s.replace(":", ".") for s in job["source_tables"] or []} & set(objets):
            lectures[nom] += 1
            derniere[nom] = max(derniere.get(nom, ""), job["started_at"][:10])

    court = {n: n.rsplit(".", 1)[1] for n in objets}
    if len(set(court.values())) != len(objets):
        raise SystemExit("Deux objets portent le même nom court")
    donnees = {
        "debut": historique["window_start"][:10],
        "fin": historique["window_end"][:10],
        "types": Counter(a["asset_type"] for a in actifs),
        "inventaire": len(actifs),
        "traitements": len(historique["jobs"]),
        "echecs": sum(j["outcome"] == "FAILED" for j in historique["jobs"]),
        "sansSource": sum(j["source_tables"] is None for j in historique["jobs"]),
        "secondes": historique["duration_seconds"],
        "objets": [
            {
                "nom": court[n],
                "jeu": n.split(".")[1],
                "vue": objets[n]["asset_type"] == "view",
                "colonnes": colonnes[n],
                "lectures": lectures[n],
                "derniere": derniere.get(n),
                "systeme": n in systeme,
            }
            for n in sorted(objets)
        ],
        "liens": [[court[a], court[b]] for a, b in liens],
    }
    (RACINE / "docs/donnees.js").write_text(
        "// Généré par scripts/generer_demo.py : ne pas modifier à la main.\n"
        f"window.DEMO = {json.dumps(donnees, ensure_ascii=False, separators=(',', ':'))};\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{len(objets)} objets, {len(liens)} liens, {donnees['traitements']} traitements")


if __name__ == "__main__":
    main()
