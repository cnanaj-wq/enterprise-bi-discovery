# Enterprise BI Discovery

**Audit automatisé du patrimoine décisionnel et préparation des migrations BI & Data.**

Enterprise BI Discovery est un démonstrateur Python conçu pour accélérer la connaissance d'un système décisionnel existant avant une migration, une modernisation ou une opération de MCO.

L'objectif : partir des métadonnées et de l'historique technique disponibles pour réduire le temps consacré aux inventaires manuels, identifier les dépendances, préparer les analyses d'impact et cibler les ateliers métier.

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB)
![BigQuery](https://img.shields.io/badge/Google%20Cloud-BigQuery-4285F4)
![Status](https://img.shields.io/badge/Status-Demonstrator-orange)

> Projet de laboratoire en cours de développement. Les résultats publiés concernent des environnements de démonstration ; ils ne constituent pas une mesure de performance en production.

## Ce que le projet apporte

| Fonctionnalité | Bénéfice attendu |
|---|---|
| Inventaire de métadonnées | Connaître les objets et structurer le périmètre d'une migration |
| Analyse SQL des vues | Identifier les flux et les dépendances entre objets |
| Analyse d'impact interactive | Explorer les dépendances amont et aval, directes et indirectes |
| Historique des traitements | Comprendre l'activité, les durées, les échecs et les volumes observés |
| Rapports HTML, SVG et PNG | Faciliter la restitution des constats et leur partage |
| Chronométrage et archivage | Tracer chaque collecte et permettre des comparaisons ultérieures |

## Premiers résultats mesurés

Exécutions de laboratoire du 16 décembre 2026, sur deux projets BigQuery.

| Indicateur | Résultat |
|---|---:|
| Projets explorés | 2 |
| Datasets | 3 |
| Tables | 28 |
| Vues | 8 |
| Colonnes | 290 |
| Objets inventoriés | 329 |
| Relations structurelles | 326 |
| Flux SQL résolus | 23 |
| Référence système historique identifiée | 1 |
| Erreurs d'analyse SQL | 0 |
| Jobs collectés sur 90 jours | 582 |
| Échecs observés | 3 |
| Durées disponibles | 582/582 |
| Temps de collecte des jobs | 6,183 s |

L'inventaire et l'historique ont été collectés dans le périmètre accessible au compte utilisé. Le lineage est déduit des définitions SQL ; son statut brut reste partiel en raison d'une référence système identifiée et classée séparément dans le rapport.

Les résultats sont propres au laboratoire, au périmètre et aux autorisations utilisés.

## Architecture

```mermaid
flowchart TD
    BQ["BigQuery : catalogue et historique des jobs"]
    C["Collectors / Connectors"]
    N["Modèle commun de métadonnées"]
    L["Lineage SQL et analyse d'impact"]
    O["Workload monitoring"]
    R["Dashboard HTML + exports SVG / PNG"]
    G["Plateforme de gouvernance existante"]
    M["Migration assessment / Quality gates"]

    BQ --> C --> N
    N --> L --> R
    N --> O --> R
    N -. Intégration future .-> G
    N -. Roadmap .-> M
```

La couche de collecte reste distincte de la restitution. Le modèle commun doit permettre d'ajouter progressivement d'autres sources et de réutiliser, si le client le souhaite, une plateforme de gouvernance déjà présente dans son SI.

## Exemple de cartographie

![Exemple de data lineage BigQuery du laboratoire](docs/architecture/bigquery-lineage.svg)

Le dashboard local permet de sélectionner un objet et de reconstruire son sous-graphe de dépendances amont et aval. Les objets sans flux SQL détecté sont présentés séparément : leur absence du graphe ne prouve pas qu'ils sont inutilisés.

## Quick start

### Prérequis

- Python 3.12 ou supérieur
- uv
- Git
- Google Cloud CLI et accès autorisé aux projets BigQuery à inventorier
- Gitleaks pour exécuter les contrôles de secrets

### Installation

```powershell
git clone https://github.com/cnanaj-wq/enterprise-bi-discovery.git
Set-Location enterprise-bi-discovery
uv sync --locked
```

Adapter la liste `PROJECTS` dans `scripts/discover_bigquery.py` et `scripts/discover_bigquery_jobs.py` à vos projets de démonstration autorisés. Les listes sont actuellement définies dans les scripts du laboratoire.

Configurer les Application Default Credentials sans déposer de clé dans le dépôt :

```powershell
gcloud auth application-default login
```

Utiliser le moindre privilège. L'accès aux métadonnées de tous les jobs nécessite les autorisations appropriées ; une authentification réussie ne garantit pas une visibilité exhaustive.

### Exécution complète

```powershell
uv run python scripts/discover_and_report.py --days 90 --limit 2000
Start-Process "reports/bigquery/latest/analyse_impact.html"
```

Cette commande lance l'inventaire, l'analyse du lineage SQL, la collecte de jobs et la génération des livrables. Chaque exécution produit un rapport local horodaté et met à jour le dossier `latest`.

### Exécution par composant

```powershell
uv run python scripts/discover_bigquery.py
uv run python scripts/discover_bigquery_jobs.py --days 90 --limit 2000
```

Pour analyser les vues d'un inventaire existant :

```powershell
uv run python scripts/discover_bigquery_lineage.py "data/normalized/bigquery/ID_DU_SCAN"
```

Remplacer `ID_DU_SCAN` par l'identifiant affiché lors de la collecte.

## Livrables locaux

```text
reports/bigquery/
├── latest/
│   ├── analyse_impact.html
│   ├── lineage.svg
│   ├── lineage.png
│   └── execution.json
└── <identifiant-execution>/
    └── mêmes livrables archivés
```

Le HTML est autonome et ne nécessite pas de serveur web. Les exports statiques facilitent la documentation et les restitutions de migration.

### Qualité logicielle

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest --cov=enterprise_bi_discovery
uv run pre-commit run --all-files
```

Les hooks locaux couvrent notamment Ruff, Pytest et Gitleaks. Des tests unitaires valident le modèle de métadonnées, les contrats de découverte et le parser SQL. Une intégration CI/CD reste à industrialiser.

## Sécurité et limites

- Collecte en lecture seule des métadonnées et statistiques techniques ; aucune requête métier lancée par les collecteurs BigQuery actuels.
- Les données brutes et normalisées, logs et rapports locaux sont exclus du suivi Git par défaut.
- Pas de conservation du SQL complet des jobs ni des adresses e-mail des utilisateurs dans l'export des jobs actuel.
- Les noms d'objets, projets, dépendances et identifiants restent des métadonnées potentiellement sensibles. N'utiliser que des exemples synthétiques ou explicitement autorisés dans le dépôt public.
- Un statut de collecte complet s'applique au périmètre et aux droits de collecte ; il ne signifie pas que tous les flux de l'entreprise ont été identifiés.
- Le lineage actuel est essentiellement au niveau table/vue. Les usages dynamiques, fonctions, scripts externes et dépendances au niveau colonne nécessitent des traitements complémentaires.
- L'historique des jobs permet d'observer les fréquences, pas de confirmer une planification configurée. Les agrégats excluent les parents/SCRIPT identifiés pour limiter le double comptage. Les statistiques absentes ne sont pas assimilées à zéro.
- Ce démonstrateur n'est pas une solution prête à déployer en production.

## Feuille de route

| Composant | État |
|---|---|
| Modèle de métadonnées commun | Implémenté |
| Inventaire BigQuery | Validé en laboratoire |
| Lineage SQL et analyse d'impact | Validés en laboratoire |
| Découverte de l'historique des jobs | Validée en laboratoire |
| Dashboard de workload | Implémenté, validation sur données réelles à consolider |
| Comparaison entre scans, détection des changements | Prévu |
| Découverte des planifications réelles | Prévu |
| Connecteurs Looker, SAS Viya, Qlik Cloud, Power BI | À développer |
| Scoring de complexité et préparation des lots de migration | Prévu |
| Quality gates et non-régression | Prévu |
| Adaptateurs DataGalaxy / DataHub et autres catalogues | Optionnels, selon le SI client |

**Principe de gouvernance :** ne pas recréer un catalogue d'entreprise existant. L'approche cible consiste à réutiliser ses connecteurs et métadonnées lorsque possible, compléter les lacunes utiles à la migration et publier les enrichissements uniquement après validation du client.

## Auteur

Cédric NANA — Consultant BI & Data indépendant.

[Portfolio](https://cnanaj-wq.github.io/)

La démarche privilégie la continuité métier, la maîtrise du patrimoine décisionnel, la qualité des données et la réduction des risques de migration.

## Licence

Aucune licence open source n'est définie à ce stade. Le dépôt public permet de présenter le démonstrateur ; les modalités de réutilisation restent à préciser.

