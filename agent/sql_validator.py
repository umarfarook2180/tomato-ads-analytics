"""Read-only SQL gatekeeper built on a real SQL parser (sqlglot), not keyword matching.

A query is accepted only if ALL of these hold:
  1. it parses (DuckDB dialect) to exactly ONE statement;
  2. the root node is a SELECT / UNION / WITH-select - never DML, DDL, COPY, PRAGMA, SET, ATTACH, ...;
  3. the syntax tree contains no write / DDL / command node anywhere (sub-queries, CTEs included);
  4. every table reference is a plain table name in the approved list (or a CTE defined in the same query) -
     so file readers such as read_csv('x'), schema-qualified names (information_schema, system tables) and
     table functions are rejected;
  5. no dangerous functions are called (file/network/system access);
  6. the statement is not absurdly long.
The executor then adds a LIMIT, a timeout and a read-only connection with external access disabled (defence in depth).
"""
from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

MAX_SQL_CHARS = 6000

FORBIDDEN_NODES = tuple(
    getattr(exp, n) for n in (
        "Insert", "Update", "Delete", "Drop", "Alter", "Create", "Command", "Merge", "TruncateTable", "Copy", "Set",
        "Use", "Pragma", "Attach", "Detach", "Transaction", "Commit", "Rollback", "LoadData", "Grant", "Revoke", "Analyze",
        "AlterTable", "Describe", "Show", "Install", "Export", "Kill", "Refresh", "Cache", "Uncache",
    ) if hasattr(exp, n)
)

FORBIDDEN_FUNCTION_PREFIXES = ("read_", "write_", "duckdb_", "pragma_", "sqlite_", "parquet_", "glob", "http", "install", "load", "export",
                               "copy", "attach", "pg_", "iceberg", "delta_", "scan_", "query", "to_csv", "to_parquet", "list_files", "getenv",
                               "current_setting", "checkpoint", "force_", "enable_", "shell", "system")


@dataclass
class ValidationResult:
    ok: bool
    reason: str = ""
    tables: tuple[str, ...] = ()


class SQLValidationError(ValueError):
    pass


def validate_sql(sql: str, allowed_tables: set[str] | frozenset[str]) -> ValidationResult:
    if not sql or not sql.strip():
        return ValidationResult(False, "Empty query.")
    if len(sql) > MAX_SQL_CHARS:
        return ValidationResult(False, f"Query too long (> {MAX_SQL_CHARS} characters).")
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.ParseError as e:
        return ValidationResult(False, f"SQL could not be parsed: {str(e)[:160]}")
    except Exception as e:  # tokenizer errors etc.
        return ValidationResult(False, f"SQL could not be parsed: {str(e)[:160]}")
    if len(statements) != 1:
        return ValidationResult(False, "Exactly one statement is allowed (multiple statements are rejected).")
    tree = statements[0]

    if not isinstance(tree, (exp.Select, exp.Union, exp.Subquery)) and not (
            isinstance(tree, exp.With) and isinstance(tree.this, (exp.Select, exp.Union))):
        return ValidationResult(False, f"Only SELECT queries are allowed (got {type(tree).__name__}).")

    for node in tree.walk():
        n = node[0] if isinstance(node, tuple) else node
        if isinstance(n, FORBIDDEN_NODES):
            return ValidationResult(False, f"Write/DDL/command operation not allowed: {type(n).__name__}.")
        if isinstance(n, (exp.Anonymous, exp.Func)):
            name = (n.name if isinstance(n, exp.Anonymous) else n.sql_name()).lower()
            if name.startswith(FORBIDDEN_FUNCTION_PREFIXES):
                return ValidationResult(False, f"Function not allowed: {name}().")

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    allowed = {t.lower() for t in allowed_tables}
    used: list[str] = []
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            return ValidationResult(False, "Table functions / file readers are not allowed.")
        if table.args.get("db") or table.args.get("catalog"):
            return ValidationResult(False, f"Schema-qualified table not allowed: {table.sql()}.")
        name = table.name.lower()
        if name in cte_names:
            continue
        if name not in allowed:
            return ValidationResult(False, f"Table '{table.name}' is not in the approved analytical tables.")
        used.append(name)
    if not used:
        return ValidationResult(False, "Query must read from an approved analytical table.")
    return ValidationResult(True, "", tuple(sorted(set(used))))


def assert_safe(sql: str, allowed_tables) -> ValidationResult:
    r = validate_sql(sql, allowed_tables)
    if not r.ok:
        raise SQLValidationError(r.reason)
    return r
