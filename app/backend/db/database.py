from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

SQLALCHEMY_DATABASE_URI = (
    "mysql+pymysql://admin:Admin2020!@31.97.250.169:3306/lacasadelvitrificado"
)

_POOL_KWARGS = {
    "pool_pre_ping": True,
    "pool_recycle": 300,
    "pool_timeout": 30,
    "pool_reset_on_return": "rollback",
    "echo": False,
}

# Pool para peticiones HTTP (FastAPI).
engine = create_engine(
    SQLALCHEMY_DATABASE_URI,
    pool_size=20,
    max_overflow=30,
    **_POOL_KWARGS,
)

# Pool separado para hilos en background (envío de campañas, etc.).
# Evita que tareas largas agoten el pool de la API.
background_engine = create_engine(
    SQLALCHEMY_DATABASE_URI,
    pool_size=5,
    max_overflow=5,
    **_POOL_KWARGS,
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
)

BackgroundSessionLocal = sessionmaker(
    bind=background_engine,
    autocommit=False,
    autoflush=False,
)

Base = declarative_base()


@contextmanager
def background_session():
    """Sesión de corta duración para trabajo en background."""
    db = BackgroundSessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db():
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _column_exists(conn, table_name, column_name):
    return conn.execute(
        text(f"SHOW COLUMNS FROM {table_name} LIKE :column_name"),
        {"column_name": column_name},
    ).fetchone()


def _table_exists(conn, table_name):
    return conn.execute(
        text("SHOW TABLES LIKE :table_name"),
        {"table_name": table_name},
    ).fetchone()


def _currency_id_by_code(conn, currency_code):
    row = conn.execute(
        text("SELECT currency_id FROM currencies WHERE currency = :currency"),
        {"currency": currency_code},
    ).fetchone()
    return int(row[0]) if row else None


def ensure_shopping_schema():
    """Asegura columnas de tipo de compra, teléfono del proveedor y monedas."""
    with engine.begin() as conn:
        if not _column_exists(conn, "shoppings", "shopping_type_id"):
            conn.execute(
                text(
                    "ALTER TABLE shoppings "
                    "ADD COLUMN shopping_type_id INT NOT NULL DEFAULT 1 "
                    "AFTER status_id"
                )
            )
        if not _column_exists(conn, "shoppings", "supplier_phone"):
            conn.execute(
                text(
                    "ALTER TABLE shoppings "
                    "ADD COLUMN supplier_phone VARCHAR(50) NULL "
                    "AFTER email"
                )
            )
        if not _column_exists(conn, "suppliers", "supplier_type_id"):
            conn.execute(
                text(
                    "ALTER TABLE suppliers "
                    "ADD COLUMN supplier_type_id INT NOT NULL DEFAULT 2 "
                    "AFTER address"
                )
            )
        conn.execute(
            text(
                "UPDATE suppliers SET supplier_type_id = 1 "
                "WHERE supplier LIKE '%Berger%'"
            )
        )
        conn.execute(
            text(
                "UPDATE suppliers SET supplier_type_id = 2 "
                "WHERE supplier NOT LIKE '%Berger%' "
                "AND (supplier_type_id IS NULL OR supplier_type_id = 0)"
            )
        )

        if not _table_exists(conn, "currencies"):
            conn.execute(
                text(
                    "CREATE TABLE currencies ("
                    "currency_id INT NOT NULL AUTO_INCREMENT, "
                    "currency VARCHAR(50) NOT NULL, "
                    "currency_symbol VARCHAR(10) NOT NULL, "
                    "PRIMARY KEY (currency_id), "
                    "UNIQUE KEY uq_currencies_currency (currency)"
                    ")"
                )
            )
        for currency_code, currency_symbol in (("CLP", "$"), ("EUR", "€"), ("USD", "US$")):
            conn.execute(
                text(
                    "INSERT INTO currencies (currency, currency_symbol) "
                    "SELECT :currency, :currency_symbol FROM DUAL "
                    "WHERE NOT EXISTS ("
                    "SELECT 1 FROM currencies WHERE currency = :currency"
                    ")"
                ),
                {"currency": currency_code, "currency_symbol": currency_symbol},
            )

        if not _column_exists(conn, "suppliers", "currency_id"):
            conn.execute(
                text(
                    "ALTER TABLE suppliers "
                    "ADD COLUMN currency_id INT NULL "
                    "AFTER supplier_type_id"
                )
            )
        if not _column_exists(conn, "shoppings", "currency_id"):
            conn.execute(
                text(
                    "ALTER TABLE shoppings "
                    "ADD COLUMN currency_id INT NULL "
                    "AFTER shopping_type_id"
                )
            )

        clp_id = _currency_id_by_code(conn, "CLP")
        eur_id = _currency_id_by_code(conn, "EUR")
        if eur_id:
            conn.execute(
                text(
                    "UPDATE suppliers SET currency_id = :eur_id "
                    "WHERE supplier LIKE '%Berger%' "
                    "AND (currency_id IS NULL OR currency_id = 0)"
                ),
                {"eur_id": eur_id},
            )
        if clp_id:
            conn.execute(
                text(
                    "UPDATE suppliers SET currency_id = :clp_id "
                    "WHERE currency_id IS NULL OR currency_id = 0"
                ),
                {"clp_id": clp_id},
            )
            conn.execute(
                text(
                    "UPDATE shoppings s "
                    "LEFT JOIN suppliers p ON p.id = s.supplier_id "
                    "SET s.currency_id = COALESCE(p.currency_id, :clp_id) "
                    "WHERE s.currency_id IS NULL OR s.currency_id = 0"
                ),
                {"clp_id": clp_id},
            )


