import re
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text

from app.backend.db import models
from app.backend.db.database import Base

BLOCKED_TABLES = {
    "users",
    "campaign_access_tokens",
}

BLOCKED_COLUMNS = {
    "hashed_password",
    "simplefactura_token",
    "password",
}

BLOCKED_SQL = re.compile(
    r"\b(insert|update|delete|drop|alter|create|grant|revoke|replace|truncate|call|load|outfile|dumpfile|into|lock|handler|sleep|benchmark|procedure|execute|prepare)\b",
    re.IGNORECASE,
)

ALLOWED_AGGREGATIONS = {"count", "sum", "avg", "min", "max"}
ALLOWED_OPERATORS = {"=", "!=", ">", ">=", "<", "<=", "like", "in", "is_null", "not_null"}


def _json_value(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def dataset_models() -> dict:
    result = {}
    for mapper in Base.registry.mappers:
        model = mapper.class_
        table = model.__tablename__
        if table in BLOCKED_TABLES:
            continue
        result[table] = model
    return result


def visible_columns(model) -> list[str]:
    return [column.name for column in model.__table__.columns if column.name not in BLOCKED_COLUMNS]


def list_datasets() -> dict:
    datasets = []
    for table, model in sorted(dataset_models().items()):
        datasets.append({
            "dataset": table,
            "columns": visible_columns(model),
        })
    return {
        "datasets": datasets,
        "notes": (
            "Usa query_data para filtros y agrupaciones, o run_readonly_query para consultas SELECT con uniones. "
            "Las tablas de usuarios y tokens de acceso no están disponibles."
        ),
    }


def _column(model, name: str):
    if name in BLOCKED_COLUMNS or name not in model.__table__.columns:
        raise ValueError(f"Columna no disponible: {name}")
    return getattr(model, name)


def query_data(
    db,
    dataset: str,
    columns: list[str] | None = None,
    filters: list[dict] | None = None,
    group_by: list[str] | None = None,
    aggregations: list[dict] | None = None,
    order_by: list[dict] | None = None,
    limit: int = 200,
) -> dict:
    from sqlalchemy import func

    models_by_table = dataset_models()
    model = models_by_table.get(dataset)
    if model is None:
        raise ValueError(f"Conjunto de datos desconocido: {dataset}. Usa list_datasets.")

    limit = max(1, min(int(limit or 200), 1000))
    group_by = group_by or []
    aggregations = aggregations or []

    selected = []
    labels = []
    if aggregations or group_by:
        for name in group_by:
            selected.append(_column(model, name).label(name))
            labels.append(name)
        for index, aggregation in enumerate(aggregations):
            function_name = str(aggregation.get("function") or "").lower()
            if function_name not in ALLOWED_AGGREGATIONS:
                raise ValueError(f"Agregación no permitida: {function_name}")
            column_name = aggregation.get("column")
            alias = aggregation.get("alias") or f"{function_name}_{column_name or 'rows'}_{index}"
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias):
                raise ValueError("Alias de agregación inválido.")
            if function_name == "count" and not column_name:
                expression = func.count()
            else:
                expression = getattr(func, function_name)(_column(model, str(column_name)))
            selected.append(expression.label(alias))
            labels.append(alias)
    else:
        chosen = columns or visible_columns(model)
        for name in chosen:
            selected.append(_column(model, name).label(name))
            labels.append(name)

    query = db.query(*selected)
    for item in filters or []:
        column = _column(model, str(item.get("column")))
        operator = str(item.get("operator") or "=").lower()
        value = item.get("value")
        if operator not in ALLOWED_OPERATORS:
            raise ValueError(f"Operador no permitido: {operator}")
        if operator == "=":
            query = query.filter(column == value)
        elif operator == "!=":
            query = query.filter(column != value)
        elif operator == ">":
            query = query.filter(column > value)
        elif operator == ">=":
            query = query.filter(column >= value)
        elif operator == "<":
            query = query.filter(column < value)
        elif operator == "<=":
            query = query.filter(column <= value)
        elif operator == "like":
            query = query.filter(column.like(f"%{value}%"))
        elif operator == "in":
            if not isinstance(value, list):
                raise ValueError("El operador in requiere una lista.")
            query = query.filter(column.in_(value))
        elif operator == "is_null":
            query = query.filter(column.is_(None))
        elif operator == "not_null":
            query = query.filter(column.isnot(None))

    if group_by:
        query = query.group_by(*[_column(model, name) for name in group_by])

    for item in order_by or []:
        name = str(item.get("column"))
        direction = str(item.get("direction") or "asc").lower()
        if name in labels and name not in visible_columns(model):
            expression = text(name)
        else:
            expression = _column(model, name)
        query = query.order_by(expression.desc() if direction == "desc" else expression.asc())

    rows = query.limit(limit).all()
    data = []
    for row in rows:
        mapping = row._mapping
        data.append({label: _json_value(mapping[label]) for label in labels})
    return {"dataset": dataset, "count": len(data), "rows": data}


def run_readonly_query(db, sql: str, limit: int = 500) -> dict:
    statement = (sql or "").strip()
    if statement.endswith(";"):
        statement = statement[:-1].strip()
    if not statement:
        raise ValueError("La consulta está vacía.")
    if ";" in statement:
        raise ValueError("Solo se permite una consulta.")
    if "--" in statement or "/*" in statement or "#" in statement:
        raise ValueError("No se permiten comentarios en la consulta.")
    if not re.match(r"^(select|with)\b", statement, re.IGNORECASE):
        raise ValueError("Solo se permiten consultas SELECT.")
    if BLOCKED_SQL.search(statement):
        raise ValueError("La consulta contiene una operación no permitida.")
    lowered = statement.lower()
    for table in BLOCKED_TABLES:
        if re.search(rf"\b{table}\b", lowered):
            raise ValueError(f"La tabla {table} no está disponible.")
    for column in BLOCKED_COLUMNS:
        if re.search(rf"\b{column}\b", lowered):
            raise ValueError(f"La columna {column} no está disponible.")

    limit = max(1, min(int(limit or 500), 1000))
    wrapped = f"SELECT * FROM ({statement}) AS mcp_report LIMIT {limit}"
    with db.get_bind().connect() as connection:
        connection.exec_driver_sql("SET SESSION TRANSACTION READ ONLY")
        try:
            result = connection.execute(text(wrapped))
            columns = list(result.keys())
            rows = [
                {column: _json_value(value) for column, value in zip(columns, row)}
                for row in result.fetchall()
            ]
        finally:
            connection.rollback()
            connection.exec_driver_sql("SET SESSION TRANSACTION READ WRITE")
            connection.commit()
    return {"count": len(rows), "columns": columns, "rows": rows}


# Imported so model registration is explicit for readers of this module.
_MODELS_MODULE = models
