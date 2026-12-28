"""Check that the warehouse answers: python ingest/test_connection.py"""

from db import connect, warehouse

conn = connect()
print(warehouse(), conn.cursor().execute("select current_database(), version()" if warehouse() == "duckdb" else
                                         "select current_version(), current_account(), current_warehouse()").fetchone())
conn.close()
