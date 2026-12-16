from sqlglot import exp, parse_one
from sqlglot.optimizer.scope import traverse_scope


def extract_table_refs(sql: str, project: str) -> set[str]:
    tree = parse_one(sql, read="bigquery")
    references: set[str] = set()

    for scope in traverse_scope(tree):
        for _, source in scope.selected_sources.values():
            if not isinstance(source, exp.Table):
                continue

            if not isinstance(source.this, exp.Identifier):
                raise ValueError("Unsupported table expression")

            if not source.db:
                raise ValueError("Unqualified table reference")

            catalog = source.catalog or project

            references.add(f"{catalog}.{source.db}.{source.name}")

    return references
