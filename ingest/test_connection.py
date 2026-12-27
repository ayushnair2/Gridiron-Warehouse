"""Check that the credentials work: python ingest/test_connection.py"""

from db import connect

with connect() as conn:
    print(conn.cursor().execute("select current_version(), current_account(), current_warehouse()").fetchone())
