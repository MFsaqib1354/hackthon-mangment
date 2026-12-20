import os
import re
import sqlite3

try:
    import pyodbc
except ImportError:
    pyodbc = None


def is_cloud_sqlite() -> bool:
    """Use SQLite automatically when pyodbc is unavailable (e.g. Vercel) or forced via env."""
    return pyodbc is None or os.getenv("HMS_USE_SQLITE", "").lower() in ("1", "true", "yes")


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


class AttrRow:
    """Row wrapper supporting both attribute (row.Col) and index access."""

    def __init__(self, columns: list[str], values: tuple):
        self._data = dict(zip(columns, values))
        self._values = values

    def __getattr__(self, name: str):
        if name in self._data:
            return self._data[name]
        raise AttributeError(name)

    def __getitem__(self, item):
        if isinstance(item, int):
            return self._values[item]
        return self._data[item]


class SQLiteCompatCursor:
    """Translates simple T-SQL queries/EXECs to SQLite for Vercel cloud demo mode."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._cur = conn.cursor()
        self.description = None

    def _translate_sql(self, sql: str) -> str:
        s = sql.replace("dbo.", "")
        s = re.sub(r"\bGETDATE\(\)", "CURRENT_TIMESTAMP", s, flags=re.IGNORECASE)
        m = re.match(r"^(\s*SELECT\s+)TOP\s+(\d+)\s+(.*)$", s, flags=re.IGNORECASE | re.DOTALL)
        if m:
            s = f"{m.group(1)}{m.group(3)} LIMIT {m.group(2)}"
        return s

    def _exec_procedure(self, sql: str, params):
        low = sql.lower()
        if "sp_getleaderboard" in low:
            hid = params[0]
            self._cur.execute(
                """
                SELECT t.TeamName, s.ProjectTitle,
                       ROUND(AVG((e.IdeaScore + e.TechScore + e.DemoScore) / 3.0), 2) AS AvgScore
                FROM Submissions s
                JOIN Teams t ON s.TeamID = t.TeamID
                JOIN Evaluations e ON e.SubmissionID = s.SubmissionID
                WHERE t.HackathonID = ?
                GROUP BY t.TeamName, s.ProjectTitle
                ORDER BY AvgScore DESC
                """,
                (hid,),
            )
            self.description = self._cur.description
        elif "sp_createteamwithcaptain" in low:
            team_name, hid, captain_id = params[0], params[1], params[2]
            self._cur.execute(
                "INSERT INTO Teams (TeamName, HackathonID, CreatedBy, TeamStatus) VALUES (?, ?, ?, 'Open')",
                (team_name, hid, captain_id),
            )
            new_id = self._cur.lastrowid
            self._cur.execute(
                "INSERT INTO TeamMembers (TeamID, UserID, MemberRole) VALUES (?, ?, 'Captain')",
                (new_id, captain_id),
            )
            self._cur.execute("SELECT ? AS CreatedTeamID", (new_id,))
            self.description = self._cur.description
        elif "sp_addteammember" in low:
            team_id, user_id = params[0], params[1]
            role = params[2] if len(params) > 2 else "Member"
            self._cur.execute(
                "SELECT h.MaxTeamSize FROM Teams t JOIN Hackathons h ON t.HackathonID = h.HackathonID WHERE t.TeamID = ?",
                (team_id,),
            )
            row = self._cur.fetchone()
            if not row:
                raise ValueError("Team not found.")
            max_size = row[0]
            self._cur.execute("SELECT COUNT(*) FROM TeamMembers WHERE TeamID = ?", (team_id,))
            curr = self._cur.fetchone()[0]
            if curr >= max_size:
                raise ValueError("Team is already full. Member not added.")
            self._cur.execute(
                "INSERT INTO TeamMembers (TeamID, UserID, MemberRole) VALUES (?, ?, ?)",
                (team_id, user_id, role),
            )
            if curr + 1 >= max_size:
                self._cur.execute("UPDATE Teams SET TeamStatus = 'Full' WHERE TeamID = ?", (team_id,))
            self.description = None
        elif "sp_submitevaluation" in low:
            sub_id, judge_id, idea, tech, demo, feedback = params
            self._cur.execute(
                "INSERT INTO Evaluations (SubmissionID, JudgeID, IdeaScore, TechScore, DemoScore, Feedback) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (sub_id, judge_id, idea, tech, demo, feedback),
            )
            self.description = None

    def execute(self, sql: str, params=()):
        stripped = sql.strip()
        if stripped.upper().startswith("EXEC "):
            self._exec_procedure(stripped, params)
            return self
        translated = self._translate_sql(sql)
        self._cur.execute(translated, params)
        self.description = self._cur.description
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        cols = [c[0] for c in self._cur.description]
        return AttrRow(cols, row)

    def fetchall(self):
        return self._cur.fetchall()


class SQLiteCompatConnection:
    """Context-manager wrapper around sqlite3.Connection matching pyodbc's interface."""

    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA foreign_keys = ON;")

    def cursor(self):
        return SQLiteCompatCursor(self._conn)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self._conn.rollback()
        self._conn.close()


def init_sqlite_schema(conn: SQLiteCompatConnection) -> None:
    """Create all tables, views, and seed data in SQLite for cloud demo mode."""
    raw = conn._conn
    raw.executescript(
        """
        CREATE TABLE IF NOT EXISTS Users (
            UserID       INTEGER PRIMARY KEY AUTOINCREMENT,
            FullName     TEXT NOT NULL,
            Email        TEXT NOT NULL UNIQUE,
            PasswordHash TEXT NOT NULL,
            UserRole     TEXT NOT NULL DEFAULT 'Participant',
            DateJoined   TEXT NOT NULL DEFAULT (DATE('now'))
        );

        CREATE TABLE IF NOT EXISTS Hackathons (
            HackathonID INTEGER PRIMARY KEY AUTOINCREMENT,
            Title       TEXT NOT NULL,
            StartDate   TEXT NOT NULL,
            EndDate     TEXT NOT NULL,
            Venue       TEXT,
            MaxTeamSize INTEGER NOT NULL DEFAULT 4 CHECK (MaxTeamSize BETWEEN 2 AND 6),
            Status      TEXT NOT NULL DEFAULT 'Upcoming' CHECK (Status IN ('Upcoming','Ongoing','Completed','Cancelled'))
        );

        CREATE TABLE IF NOT EXISTS Registrations (
            RegistrationID INTEGER PRIMARY KEY AUTOINCREMENT,
            UserID         INTEGER NOT NULL REFERENCES Users(UserID),
            HackathonID    INTEGER NOT NULL REFERENCES Hackathons(HackathonID),
            RegisteredOn   TEXT NOT NULL DEFAULT (DATETIME('now')),
            UNIQUE (UserID, HackathonID)
        );

        CREATE TABLE IF NOT EXISTS Mentors (
            MentorID    INTEGER PRIMARY KEY AUTOINCREMENT,
            UserID      INTEGER NOT NULL REFERENCES Users(UserID),
            HackathonID INTEGER NOT NULL REFERENCES Hackathons(HackathonID),
            UNIQUE (UserID, HackathonID)
        );

        CREATE TABLE IF NOT EXISTS Judges (
            JudgeID     INTEGER PRIMARY KEY AUTOINCREMENT,
            UserID      INTEGER NOT NULL REFERENCES Users(UserID),
            HackathonID INTEGER NOT NULL REFERENCES Hackathons(HackathonID),
            UNIQUE (UserID, HackathonID)
        );

        CREATE TABLE IF NOT EXISTS Teams (
            TeamID      INTEGER PRIMARY KEY AUTOINCREMENT,
            TeamName    TEXT NOT NULL,
            HackathonID INTEGER NOT NULL REFERENCES Hackathons(HackathonID),
            CreatedBy   INTEGER NOT NULL REFERENCES Users(UserID),
            TeamStatus  TEXT NOT NULL DEFAULT 'Open' CHECK (TeamStatus IN ('Open','Full','Submitted')),
            UNIQUE (TeamName, HackathonID)
        );

        CREATE TABLE IF NOT EXISTS TeamMembers (
            MemberID   INTEGER PRIMARY KEY AUTOINCREMENT,
            TeamID     INTEGER NOT NULL REFERENCES Teams(TeamID),
            UserID     INTEGER NOT NULL REFERENCES Users(UserID),
            MemberRole TEXT NOT NULL DEFAULT 'Member' CHECK (MemberRole IN ('Captain','Member')),
            UNIQUE (TeamID, UserID)
        );

        CREATE TABLE IF NOT EXISTS Submissions (
            SubmissionID INTEGER PRIMARY KEY AUTOINCREMENT,
            TeamID       INTEGER NOT NULL REFERENCES Teams(TeamID),
            ProjectTitle TEXT NOT NULL,
            ProjectLink  TEXT
        );

        CREATE TABLE IF NOT EXISTS Evaluations (
            EvaluationID INTEGER PRIMARY KEY AUTOINCREMENT,
            SubmissionID INTEGER NOT NULL REFERENCES Submissions(SubmissionID),
            JudgeID      INTEGER REFERENCES Judges(JudgeID),
            IdeaScore    REAL NOT NULL CHECK (IdeaScore >= 0 AND IdeaScore <= 10),
            TechScore    REAL NOT NULL CHECK (TechScore >= 0 AND TechScore <= 10),
            DemoScore    REAL NOT NULL CHECK (DemoScore >= 0 AND DemoScore <= 10),
            Feedback     TEXT
        );

        CREATE TABLE IF NOT EXISTS Awards (
            AwardID      INTEGER PRIMARY KEY AUTOINCREMENT,
            HackathonID  INTEGER NOT NULL REFERENCES Hackathons(HackathonID),
            SubmissionID INTEGER NOT NULL REFERENCES Submissions(SubmissionID),
            AwardTitle   TEXT NOT NULL DEFAULT 'Winner',
            UNIQUE (HackathonID, SubmissionID)
        );

        CREATE TABLE IF NOT EXISTS ActivityLog (
            LogID      INTEGER PRIMARY KEY AUTOINCREMENT,
            TableName  TEXT,
            ActionDone TEXT,
            RecordID   INTEGER,
            ChangedOn  TEXT DEFAULT (DATETIME('now'))
        );

        CREATE TABLE IF NOT EXISTS HackathonReactions (
            ReactionID   INTEGER PRIMARY KEY AUTOINCREMENT,
            HackathonID  INTEGER NOT NULL REFERENCES Hackathons(HackathonID) ON DELETE CASCADE,
            UserID       INTEGER NOT NULL REFERENCES Users(UserID) ON DELETE CASCADE,
            ReactionType TEXT NOT NULL CHECK (ReactionType IN ('Like','Dislike')),
            CreatedOn    TEXT NOT NULL DEFAULT (DATETIME('now')),
            UNIQUE (HackathonID, UserID)
        );

        CREATE TABLE IF NOT EXISTS HackathonComments (
            CommentID   INTEGER PRIMARY KEY AUTOINCREMENT,
            HackathonID INTEGER NOT NULL REFERENCES Hackathons(HackathonID) ON DELETE CASCADE,
            UserID      INTEGER NOT NULL REFERENCES Users(UserID) ON DELETE CASCADE,
            CommentText TEXT NOT NULL,
            CreatedOn   TEXT NOT NULL DEFAULT (DATETIME('now'))
        );

        CREATE TRIGGER IF NOT EXISTS trg_SubmissionAudit_Insert
        AFTER INSERT ON Submissions
        BEGIN
            INSERT INTO ActivityLog (TableName, ActionDone, RecordID) VALUES ('Submissions', 'INSERT', NEW.SubmissionID);
        END;

        CREATE TRIGGER IF NOT EXISTS trg_SubmissionAudit_Delete
        AFTER DELETE ON Submissions
        BEGIN
            INSERT INTO ActivityLog (TableName, ActionDone, RecordID) VALUES ('Submissions', 'DELETE', OLD.SubmissionID);
        END;

        CREATE VIEW IF NOT EXISTS vw_TeamDetails AS
        SELECT t.TeamName, h.Title AS Hackathon, u.FullName AS Member, tm.MemberRole
        FROM Teams t
        JOIN Hackathons h ON t.HackathonID = h.HackathonID
        JOIN TeamMembers tm ON t.TeamID = tm.TeamID
        JOIN Users u ON tm.UserID = u.UserID;

        CREATE VIEW IF NOT EXISTS vw_Leaderboard AS
        SELECT h.Title AS Hackathon, t.TeamName, s.ProjectTitle,
               ROUND(AVG((e.IdeaScore + e.TechScore + e.DemoScore) / 3.0), 2) AS AvgScore
        FROM Submissions s
        JOIN Teams t ON s.TeamID = t.TeamID
        JOIN Hackathons h ON t.HackathonID = h.HackathonID
        JOIN Evaluations e ON e.SubmissionID = s.SubmissionID
        GROUP BY h.Title, t.TeamName, s.ProjectTitle;

        CREATE VIEW IF NOT EXISTS vw_MonthlyEventStats AS
        SELECT strftime('%Y', h.StartDate) AS EventYear,
               strftime('%m', h.StartDate) AS EventMonth,
               COUNT(DISTINCT h.HackathonID) AS TotalHackathons,
               COUNT(DISTINCT r.RegistrationID) AS TotalRegistrations,
               COUNT(DISTINCT t.TeamID) AS TotalTeams,
               COUNT(DISTINCT s.SubmissionID) AS TotalSubmissions
        FROM Hackathons h
        LEFT JOIN Registrations r ON h.HackathonID = r.HackathonID
        LEFT JOIN Teams t ON h.HackathonID = t.HackathonID
        LEFT JOIN Submissions s ON t.TeamID = s.TeamID
        GROUP BY strftime('%Y', h.StartDate), strftime('%m', h.StartDate);

        CREATE VIEW IF NOT EXISTS vw_MostActiveParticipants AS
        SELECT u.UserID, u.FullName, u.Email,
               COUNT(DISTINCT r.HackathonID) AS HackathonsRegistered,
               COUNT(DISTINCT tm.TeamID) AS TeamsJoined
        FROM Users u
        LEFT JOIN Registrations r ON u.UserID = r.UserID
        LEFT JOIN TeamMembers tm ON u.UserID = tm.UserID
        WHERE u.UserRole = 'Participant'
        GROUP BY u.UserID, u.FullName, u.Email;

        CREATE VIEW IF NOT EXISTS vw_WinnerHistory AS
        SELECT h.Title AS Hackathon, h.StartDate, a.AwardTitle, t.TeamName, s.ProjectTitle,
               ROUND(AVG((e.IdeaScore + e.TechScore + e.DemoScore) / 3.0), 2) AS AvgScore
        FROM Awards a
        JOIN Hackathons h ON a.HackathonID = h.HackathonID
        JOIN Submissions s ON a.SubmissionID = s.SubmissionID
        JOIN Teams t ON s.TeamID = t.TeamID
        LEFT JOIN Evaluations e ON s.SubmissionID = e.SubmissionID
        GROUP BY h.Title, h.StartDate, a.AwardTitle, t.TeamName, s.ProjectTitle;
        """
    )

    if raw.execute("SELECT COUNT(*) FROM Users").fetchone()[0] == 0:
        raw.executescript(
            """
            INSERT INTO Users (FullName, Email, PasswordHash, UserRole) VALUES
            ('Ahmed Khan',      'ahmed.khan@example.com',  'HASH001', 'Participant'),
            ('Sara Malik',      'sara.malik@example.com',  'HASH002', 'Participant'),
            ('Bilal Ahmed',     'bilal.ahmed@example.com', 'HASH003', 'Participant'),
            ('Dr. Ayesha Noor', 'ayesha.noor@example.com', 'HASH004', 'Judge'),
            ('Hassan Raza',     'hassan.raza@example.com', 'HASH005', 'Mentor'),
            ('Zainab Iqbal',    'zainab.iqbal@example.com','HASH006', 'Participant'),
            ('Usman Ali',       'usman.ali@example.com',   'HASH007', 'Participant'),
            ('System Admin',    'admin123@gmail.com',      'admin123','Admin');

            INSERT INTO Hackathons (Title, StartDate, EndDate, Venue, MaxTeamSize, Status) VALUES
            ('CodeFest 2026', '2026-09-12 09:00', '2026-09-13 18:00', 'SZABIST Islamabad', 4, 'Completed'),
            ('AI Hack Night', '2026-12-05 20:00', '2026-12-06 08:00', 'Online', 3, 'Ongoing');

            INSERT INTO Registrations (UserID, HackathonID) VALUES (1,1),(2,1),(3,1),(6,1),(7,1),(1,2),(2,2);
            INSERT INTO Mentors (UserID, HackathonID) VALUES (5,1),(5,2);
            INSERT INTO Judges (UserID, HackathonID) VALUES (4,1),(4,2);

            INSERT INTO Teams (TeamName, HackathonID, CreatedBy, TeamStatus) VALUES
            ('Byte Builders', 1, 1, 'Submitted'),
            ('Logic Lords',   1, 2, 'Open');

            INSERT INTO TeamMembers (TeamID, UserID, MemberRole) VALUES
            (1, 1, 'Captain'), (1, 3, 'Member'), (2, 2, 'Captain');

            INSERT INTO Submissions (TeamID, ProjectTitle, ProjectLink) VALUES
            (1, 'Smart Attendance App', 'github.com/ahmedk/smart-attendance'),
            (2, 'Bus Tracker System',   'github.com/saram/bus-tracker');

            INSERT INTO Evaluations (SubmissionID, JudgeID, IdeaScore, TechScore, DemoScore, Feedback) VALUES
            (1, 1, 8.0, 9.0, 7.0, 'Very clean code, demo could be smoother.'),
            (2, 1, 7.0, 7.0, 8.0, 'Good idea, needs more testing.');

            INSERT INTO Awards (HackathonID, SubmissionID, AwardTitle) VALUES (1, 1, '1st Place');
            """
        )
    raw.commit()


def get_connection():
    """Return a SQL Server connection locally or a SQLite demo connection in the cloud."""
    if is_cloud_sqlite():
        db_path = os.getenv("HMS_SQLITE_PATH", "/tmp/hackathon_demo.db" if os.name != "nt" else os.path.join(os.path.dirname(__file__), "hackathon_demo.db"))
        conn = SQLiteCompatConnection(db_path)
        init_sqlite_schema(conn)
        return conn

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
    """Convert all rows from a cursor into a list of dictionaries."""
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]
