import os
import pyodbc


def get_sql_server_driver() -> str:
    """Return the newest available SQL Server ODBC driver on this machine."""
    preferred = [
        "ODBC Driver 18 for SQL Server",
        "ODBC Driver 17 for SQL Server",
        "ODBC Driver 13 for SQL Server",
        "SQL Server Native Client 11.0",
        "SQL Server",
    ]
    installed = set(pyodbc.drivers())
    for driver in preferred:
        if driver in installed:
            return driver
    return "ODBC Driver 17 for SQL Server"


def get_connection() -> pyodbc.Connection:
    """Create a connection to the local HackathonManagement SQL Server database."""
    server = os.getenv("HMS_DB_SERVER", r".\SQLEXPRESS")
    database = os.getenv("HMS_DB_NAME", "HackathonManagement")
    driver = os.getenv("HMS_DB_DRIVER", get_sql_server_driver())

    conn_str = (
        f"DRIVER={{{driver}}};"
        f"SERVER={server};"
        f"DATABASE={database};"
        "Trusted_Connection=yes;"
        "TrustServerCertificate=yes;"
    )
    return pyodbc.connect(conn_str, timeout=5)


def rows_to_dicts(cursor: pyodbc.Cursor) -> list[dict]:
    """Convert all rows from a pyodbc cursor into a list of dictionaries."""
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]
