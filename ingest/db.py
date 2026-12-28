"""The warehouse, whichever database it is. WAREHOUSE picks it: `duckdb` (the default) is one
local file and needs no account; `snowflake` needs the SNOWFLAKE_ settings and a key.

Both hold the same schemas and tables under the name NFL_ANALYTICS, so the SQL elsewhere is
shared. A DuckDB connection answers to the few parts of Snowflake's cursor this project uses.
"""

import os
import warnings
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

DATABASE = "NFL_ANALYTICS"
WAREHOUSES = ("duckdb", "snowflake")


def warehouse() -> str:
    w = os.environ.get("WAREHOUSE", "duckdb").strip().lower()
    if w not in WAREHOUSES:
        raise ValueError(f"WAREHOUSE must be one of {WAREHOUSES}, got {w!r}")
    return w


def duckdb_path() -> Path:
    # DuckDB names a database after its file, and three-part table names rely on that
    return Path(os.environ.get("DUCKDB_PATH") or Path(__file__).resolve().parents[1] / "data" / "nfl_analytics.duckdb")


def connect(read_only: bool = False):
    return DuckConnection(duckdb_path(), read_only) if warehouse() == "duckdb" else _snowflake()


def write_table(conn, df, schema: str, table: str, overwrite: bool = True, temp: bool = False) -> int:
    """Create `table` from a polars or pandas frame, or append to it, and return the rows written."""
    if isinstance(conn, DuckConnection):
        return conn.write(df, schema, table, overwrite)
    from snowflake.connector.pandas_tools import write_pandas
    if not isinstance(df, pd.DataFrame):
        df = _to_pandas(df)
    # unquoted so Snowflake uppercases columns and dbt can reference them without quotes
    _, _, rows, _ = write_pandas(conn, df, table_name=table, database=DATABASE, schema=schema, auto_create_table=True,
                                 overwrite=overwrite, quote_identifiers=False, use_logical_type=True,
                                 table_type="temp" if temp else "")
    return rows


# --- duckdb ------------------------------------------------------------------------

class DuckCursor:
    def __init__(self, con):
        self._con, self.rowcount = con, None

    def execute(self, sql: str, params=()):
        self._con.execute(sql.replace("%s", "?"), list(params))
        # DuckDB answers an insert or a delete with one row: how many it touched
        if sql.lstrip()[:6].lower() in ("insert", "delete"):
            self.rowcount = self._con.fetchone()[0]
        return self

    def fetchone(self):
        return self._con.fetchone()

    def fetchall(self):
        return self._con.fetchall()

    def fetch_pandas_all(self) -> pd.DataFrame:
        """Column names in upper case, as Snowflake returns them. Integers come as 32 bits where they
        fit: half the memory on the site, and wide enough that a page's sums can't overflow."""
        import pyarrow as pa
        with warnings.catch_warnings():  # it suggests an API that takes no parameters
            warnings.simplefilter("ignore", UserWarning)
            t = self._con.to_arrow_table()
        for i, f in enumerate(t.schema):
            whole = pa.types.is_integer(f.type) or pa.types.is_decimal(f.type) and f.type.scale == 0
            if whole:  # a sum of integers arrives as a decimal
                try:
                    t = t.set_column(i, f.name, t.column(i).cast(pa.int32()))
                except pa.ArrowInvalid:
                    t = t.set_column(i, f.name, t.column(i).cast(pa.int64()))
            elif pa.types.is_decimal(f.type):
                t = t.set_column(i, f.name, t.column(i).cast(pa.float64()))
        return t.rename_columns([c.upper() for c in t.column_names]).to_pandas()

    def close(self):
        self._con.close()


class DuckConnection:
    def __init__(self, path, read_only: bool = False):
        import duckdb
        if not read_only:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._con, self._open = duckdb.connect(str(path), read_only=read_only), True

    def cursor(self) -> DuckCursor:
        return DuckCursor(self._con.cursor())

    def write(self, df, schema: str, table: str, overwrite: bool) -> int:
        con = self._con.cursor()
        con.execute(f"create schema if not exists {DATABASE}.{schema}")
        con.register("frame", df if isinstance(df, pd.DataFrame) else df.to_arrow())
        # one width for whole numbers and one for fractions: nflverse's files differ from season to
        # season, and a column's type must not depend on which seasons were loaded
        wide = [f'"{name}"::{"bigint" if "INT" in kind else "double"} as "{name}"'
                for name, kind, *_ in con.execute("describe select * from frame").fetchall()
                if "INT" in kind or kind in ("FLOAT", "DOUBLE") or kind.startswith("DECIMAL")]
        rows = f"select *{f' replace ({", ".join(wide)})' if wide else ''} from frame"
        target = f"{DATABASE}.{schema}.{table}"
        con.execute(f"create or replace table {target} as {rows}" if overwrite else f"insert into {target} by name {rows}")
        n = con.fetchone()[0]
        con.close()
        return n

    def is_closed(self) -> bool:
        return not self._open

    def close(self):
        self._con.close()
        self._open = False


# --- snowflake ---------------------------------------------------------------------

def _snowflake():
    from cryptography.hazmat.primitives import serialization
    import snowflake.connector
    with open(os.path.expanduser(os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"]), "rb") as f:
        p_key = serialization.load_pem_private_key(f.read(), password=None)

    pkb = p_key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        private_key=pkb,
        role=os.environ["SNOWFLAKE_ROLE"],
        warehouse=os.environ["SNOWFLAKE_WAREHOUSE"],
        database=os.environ["SNOWFLAKE_DATABASE"],
        schema=os.environ["SNOWFLAKE_SCHEMA"],
    )


def _to_pandas(df) -> pd.DataFrame:
    import polars as pl
    # a String column that is all-null in this batch converts to object-of-None, which
    # Snowflake types as NUMBER; carry Polars' String dtype through so it lands as TEXT
    str_cols = [c for c, t in zip(df.columns, df.dtypes) if t == pl.String]
    # nullable integers for the same reason: a plain integer column turns to float when the
    # batch holds a null, so its type would depend on which seasons were loaded
    int_cols = [c for c, t in zip(df.columns, df.dtypes) if t.is_integer()]
    pdf = df.to_pandas()
    pdf[str_cols] = pdf[str_cols].astype("string")
    pdf[int_cols] = pdf[int_cols].astype("Int64")
    return pdf
