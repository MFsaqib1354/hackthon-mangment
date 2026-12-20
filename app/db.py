import os

try:
    import pyodbc
except ImportError:
    pyodbc = None


def get_sql_server_driver() -> str:
    """Return the newest available SQL Server ODBC driver on this machine."""
    if pyodbc is None:
        return "ODBC Driver 18 for SQL Server"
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


def get_connection():
    """Create a connection to the HackathonManagement SQL Server database."""
    if pyodbc is None:
        raise RuntimeError("SQL Server ODBC driver (pyodbc) is not available in this cloud environment. Run locally for full SQL Server access.")

    custom_conn = os.getenv("HMS_DB_CONN_STR")
    if custom_conn:
        return pyodbc.connect(custom_conn, timeout=5)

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


def rows_to_dicts(cursor) -> list[dict]:
    """Convert all rows from a pyodbc cursor into a list of dictionaries."""
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]
