"""Load the warehouse: the staging tables, the star schema and the quarantine, in one transaction."""
from pathlib import Path

import duckdb

SCHEMA_SQL = Path(__file__).with_name("schema.sql")
WAREHOUSE_TABLES = ["dim_country", "dim_month", "fact_country_month", "quarantine"]


def table_checksum(con, table):
    """A fingerprint of a table's content: the md5 of all its rows, sorted. Equal checksums mean
    identical tables, which is how the log proves that a re-run changes nothing."""
    query = f"SELECT md5(coalesce(string_agg(t::VARCHAR, '\n' ORDER BY t::VARCHAR), '')) FROM {table} AS t"
    return con.execute(query).fetchone()[0]


def load_warehouse(db_path, warehouse, staging):
    """Replace every table in one transaction, then return each table's row count and checksum.

    warehouse: one DataFrame per table of schema.sql (its columns are inserted in the schema's order).
    staging: DataFrames stored as they are in the "staging" schema.
    If anything fails, the transaction is rolled back and the previous warehouse stays as it was.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as con:
        con.begin()
        try:
            con.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
            for name, df in staging.items():
                con.register("incoming", df)
                con.execute(f"CREATE OR REPLACE TABLE staging.{name} AS SELECT * FROM incoming")
                con.unregister("incoming")
            for name in WAREHOUSE_TABLES:
                columns = [row[0] for row in con.execute(f"DESCRIBE {name}").fetchall()]
                con.register("incoming", warehouse[name][columns])
                con.execute(f"INSERT INTO {name} SELECT * FROM incoming")
                con.unregister("incoming")
            con.commit()
        except Exception:
            con.rollback()
            raise

        tables = WAREHOUSE_TABLES + [f"staging.{name}" for name in staging]
        return {table: {"rows": con.execute(f"SELECT count(*) FROM {table}").fetchone()[0],
                        "checksum": table_checksum(con, table)}
                for table in tables}
