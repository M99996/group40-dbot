import ast
import json

import psycopg2

from multiagents.tools.index_advisor.index_selection.selection_utils.postgres_dbms import PostgresDatabaseConnector
from multiagents.tools.index_advisor.index_selection.selection_utils import selec_com
from multiagents.tools.index_advisor.configs import get_index_result
from multiagents.tools.metrics import advisor
from configs import POSTGRESQL_CONFIG
from multiagents.tools.metrics import get_workload_statistics
from multiagents.initialization import LANGUAGE

FUNCTION_DEFINITION = {
    "optimize_index_selection": {
        "name": "optimize_index_selection",
        "description":
            "使用索引选择算法返回推荐的索引。" if LANGUAGE == "zh"
            else "returns the recommended index by running the index selection algorithm.",
        "parameters": {'type': 'object', 'properties': {}}
    }
}

def optimize_index_selection(start_time: int, end_time: int):
    """Recommend hypothetical indexes using the recorded workload statistics for the case."""
    workload_statistics = get_workload_statistics()
    if isinstance(workload_statistics, str):
        try:
            workload_statistics = ast.literal_eval(workload_statistics) if workload_statistics.strip() else []
        except (ValueError, SyntaxError):
            return json.dumps({"status": "invalid_data", "reason": "The workload statistics are not readable."})
    if not workload_statistics:
        return json.dumps({
            "status": "missing_data",
            "reason": "No recorded workload statistics with SQL templates are available for index recommendation.",
        })
    if not isinstance(workload_statistics, list) or any(
        not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip()
                                             for key in ("dbname", "sql")) or "calls" not in row
        for row in workload_statistics
    ):
        return json.dumps({
            "status": "invalid_data",
            "reason": "Index recommendation requires database names, SQL templates and call counts.",
        })

    databases = {}
    for query_template in workload_statistics:
        databases.setdefault(query_template["dbname"], []).append(
            {"sql": query_template["sql"], "frequency": query_template["calls"]},
        )

    recommendations = []
    for dbname, workload in databases.items():
        db_config = {"postgresql": {**POSTGRESQL_CONFIG, "dbname": dbname}}
        try:
            connector = PostgresDatabaseConnector(db_config, autocommit=True, readonly=True)
            try:
                _, columns, sampled_values = selec_com.get_columns_from_db(connector)
                indexes, baseline, estimated = get_index_result(advisor, workload, connector, columns, sampled_values)
            finally:
                connector.close()
        except psycopg2.Error:
            return json.dumps({"status": "unavailable", "reason": "PostgreSQL could not complete read-only index evaluation."})
        except RuntimeError as error:
            return json.dumps({"status": "unavailable", "reason": str(error)})
        if indexes:
            recommendations.append({"database": dbname, "indexes": indexes, "baseline_cost": baseline,
                                    "estimated_cost": estimated})

    return json.dumps({"status": "available", "recommended_indexes": recommendations}, ensure_ascii=False)


if __name__ == '__main__':
    kwargs={'start_time': '2023-10-15 23:09:49', 'end_time': '2023-10-15 23:12:49'}
    index_advice=optimize_index_selection(**kwargs)
    print(index_advice)