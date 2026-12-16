from enterprise_bi_discovery.parsers.sql_lineage import extract_table_refs


def test_simple_table() -> None:
    sql = "SELECT * FROM `project.raw.contracts`"
    assert extract_table_refs(sql, "project") == {"project.raw.contracts"}


def test_cte_is_not_a_physical_table() -> None:
    sql = """
        WITH contracts AS (
            SELECT * FROM `project.raw.contracts`
        )
        SELECT * FROM contracts
    """
    assert extract_table_refs(sql, "project") == {"project.raw.contracts"}


def test_cross_project_lineage() -> None:
    sql = """
        SELECT *
        FROM `project-a.raw.contracts` a
        JOIN `project-b.raw.customers` b
          ON a.customer_id = b.customer_id
    """
    assert extract_table_refs(sql, "project-a") == {
        "project-a.raw.contracts",
        "project-b.raw.customers",
    }
