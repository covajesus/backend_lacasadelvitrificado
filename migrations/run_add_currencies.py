"""Crea currencies, agrega currency_id y deja CLP por defecto / EUR en Berger."""

from __future__ import annotations

import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from backend.db.database import SQLALCHEMY_DATABASE_URI  # noqa: E402


def _parse_mysql_uri(uri: str) -> dict[str, str | int]:
    without_scheme = uri.split("://", 1)[1]
    auth, host_db = without_scheme.split("@", 1)
    user, password = auth.split(":", 1)
    host_port, database = host_db.split("/", 1)
    if ":" in host_port:
        host, port = host_port.split(":", 1)
    else:
        host, port = host_port, "3306"
    return {
        "user": user,
        "password": password,
        "host": host,
        "port": int(port),
        "database": database,
    }


def _column_exists(cur, table_name: str, column_name: str) -> bool:
    cur.execute(f"SHOW COLUMNS FROM {table_name} LIKE %s", (column_name,))
    return cur.fetchone() is not None


def _table_exists(cur, table_name: str) -> bool:
    cur.execute("SHOW TABLES LIKE %s", (table_name,))
    return cur.fetchone() is not None


def main() -> None:
    cfg = _parse_mysql_uri(SQLALCHEMY_DATABASE_URI)
    conn = pymysql.connect(
        host=cfg["host"],
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        port=int(cfg["port"]),
        charset="utf8mb4",
    )
    try:
        with conn.cursor() as cur:
            if not _table_exists(cur, "currencies"):
                cur.execute(
                    """
                    CREATE TABLE currencies (
                      currency_id INT NOT NULL AUTO_INCREMENT,
                      currency VARCHAR(50) NOT NULL,
                      currency_symbol VARCHAR(10) NOT NULL,
                      PRIMARY KEY (currency_id),
                      UNIQUE KEY uq_currencies_currency (currency)
                    )
                    """
                )
                print("OK: tabla currencies creada")
            else:
                print("SKIP: tabla currencies ya existe")

            for code, symbol in (("CLP", "$"), ("EUR", "€"), ("USD", "US$")):
                cur.execute("SELECT currency_id FROM currencies WHERE currency = %s", (code,))
                if cur.fetchone() is None:
                    cur.execute(
                        "INSERT INTO currencies (currency, currency_symbol) VALUES (%s, %s)",
                        (code, symbol),
                    )
                    print(f"OK: moneda {code} insertada")
                else:
                    print(f"SKIP: moneda {code} ya existe")

            if not _column_exists(cur, "suppliers", "currency_id"):
                cur.execute(
                    "ALTER TABLE suppliers ADD COLUMN currency_id INT NULL AFTER supplier_type_id"
                )
                print("OK: suppliers.currency_id agregada")
            else:
                print("SKIP: suppliers.currency_id ya existe")

            if not _column_exists(cur, "shoppings", "currency_id"):
                cur.execute(
                    "ALTER TABLE shoppings ADD COLUMN currency_id INT NULL AFTER shopping_type_id"
                )
                print("OK: shoppings.currency_id agregada")
            else:
                print("SKIP: shoppings.currency_id ya existe")

            cur.execute("SELECT currency_id FROM currencies WHERE currency = 'CLP'")
            clp_id = cur.fetchone()[0]
            cur.execute("SELECT currency_id FROM currencies WHERE currency = 'EUR'")
            eur_id = cur.fetchone()[0]

            cur.execute(
                """
                UPDATE suppliers
                SET currency_id = %s
                WHERE supplier LIKE %s
                """,
                (eur_id, "%Berger%"),
            )
            cur.execute(
                """
                UPDATE suppliers
                SET currency_id = %s
                WHERE currency_id IS NULL
                """,
                (clp_id,),
            )
            cur.execute(
                """
                UPDATE shoppings s
                LEFT JOIN suppliers p ON p.id = s.supplier_id
                SET s.currency_id = COALESCE(p.currency_id, %s)
                WHERE s.currency_id IS NULL
                """,
                (clp_id,),
            )
        conn.commit()
        print("Migración de monedas completada")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
