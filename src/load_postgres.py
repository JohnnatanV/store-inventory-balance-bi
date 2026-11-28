import getpass                                                                                                
import os
from pathlib import Path

import polars as pl
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLEAN_PARQUET = PROJECT_ROOT / "data" / "processed" / "inventory_clean.parquet"
SCHEMA = "inventory_bi"
TABLE = "stg_inventory_daily"


def main() -> None:
    user = os.environ.get("PGUSER", "johnnatan")
    host = os.environ.get("PGHOST", "localhost")
    port = os.environ.get("PGPORT", "5432")
    database = os.environ.get("PGDATABASE", "bi_db")
    password = os.environ.get("PGPASSWORD") or getpass.getpass(
        f"Contraseña de PostgreSQL para '{user}@{host}:{port}/{database}': "
    )

    engine = create_engine(f"postgresql+psycopg://{user}:{password}@{host}:{port}/{database}")

    print(f"Leyendo {CLEAN_PARQUET}...")
    df = pl.read_parquet(CLEAN_PARQUET)

    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA};"))

    print(f"Cargando {df.height:,} filas en {SCHEMA}.{TABLE}...")
    df.to_pandas().to_sql(
        TABLE,
        engine,
        schema=SCHEMA,
        if_exists="replace",
        index=False,
        method="multi",
        chunksize=2000,
    )

    with engine.connect() as conn:
        count = conn.execute(text(f"SELECT COUNT(*) FROM {SCHEMA}.{TABLE};")).scalar_one()

    print(f"[OK] {SCHEMA}.{TABLE} listo en PostgreSQL con {count:,} filas.")

if __name__ == "__main__":
    main()
