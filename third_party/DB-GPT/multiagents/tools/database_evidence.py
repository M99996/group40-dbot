"""Read case evidence and collect PostgreSQL snapshots in a read-only transaction."""

import json


DATABASE_EVIDENCE_HEADING = "## Recorded database evidence"


def _recorded_list(case, field, fields, valid_entry, *, allow_empty=False):
    value = case.get(field)
    if value is None or (value == [] and not allow_empty):
        return {"status": "missing_data", "reason": f"The case contains no recorded {field.replace('_', ' ')}."}
    if not isinstance(value, list) or not all(isinstance(row, dict) and valid_entry(row) for row in value):
        return {"status": "invalid_data", "reason": f"The recorded {field.replace('_', ' ')} has an invalid format."}
    return {"status": "available", "entries": [{key: row[key] for key in fields} for row in value]}


def format_recorded_database_evidence(case):
    """Use only the current case's records, including a recorded empty index inventory."""
    plans = _recorded_list(
        case, "execution_plans", ("sql", "plan"),
        lambda row: isinstance(row.get("sql"), str) and bool(row["sql"].strip())
        and isinstance(row.get("plan"), dict) and bool(row["plan"]),
    )
    index_fields = ("schema", "table", "name", "definition")
    indexes = _recorded_list(
        case, "existing_indexes", index_fields,
        lambda row: all(isinstance(row.get(key), str) and row[key] for key in index_fields),
        allow_empty=True,
    )
    evidence = {"execution_plans": plans, "existing_indexes": indexes}
    context = case.get("database_evidence_context")
    if isinstance(context, dict):
        evidence["context"] = {key: context[key] for key in ("database", "schema", "observed_at", "plan_kind")
                               if isinstance(context.get(key), str)}
    return f"{DATABASE_EVIDENCE_HEADING}\n{json.dumps(evidence, ensure_ascii=False)}\n"


def collect_database_evidence(connection, queries, *, schema="public"):
    """Collect the index inventory and estimated plans for trusted SELECT statements."""
    import sqlparse

    statements = []
    for query in dict.fromkeys(queries):
        parsed = sqlparse.parse(query)
        if len(parsed) != 1 or parsed[0].get_type() != "SELECT":
            raise ValueError("Expected a single SELECT statement for each estimated plan.")
        statements.append(str(parsed[0]))

    connection.set_session(isolation_level="REPEATABLE READ", readonly=True, autocommit=False)
    with connection, connection.cursor() as cursor:
        cursor.execute("SHOW transaction_read_only")
        if cursor.fetchone()[0] != "on":
            raise RuntimeError("PostgreSQL did not start a read-only transaction.")
        cursor.execute("SET LOCAL statement_timeout = '5s'")
        cursor.execute("SELECT current_database(), transaction_timestamp()")
        database, observed_at = cursor.fetchone()
        cursor.execute(
            "SELECT schemaname, tablename, indexname, indexdef FROM pg_catalog.pg_indexes "
            "WHERE schemaname = %s ORDER BY tablename, indexname", (schema,),
        )
        indexes = [dict(zip(("schema", "table", "name", "definition"), row)) for row in cursor.fetchall()]
        plans = []
        for statement in statements:
            cursor.execute("EXPLAIN (FORMAT JSON) " + statement)
            plans.append({"sql": statement, "plan": cursor.fetchone()[0][0]["Plan"]})

    return {
        "database_evidence_context": {"database": database, "schema": schema, "observed_at": observed_at.isoformat(),
                                      "plan_kind": "estimated", "transaction_read_only": True},
        "execution_plans": plans,
        "existing_indexes": indexes,
    }
