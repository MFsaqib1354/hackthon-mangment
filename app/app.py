import os
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
try:
    import pyodbc
except ImportError:
    pyodbc = None
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_connection, is_cloud_sqlite, rows_to_dicts

app = Flask(__name__)
app.secret_key = os.getenv("HMS_SECRET_KEY", "hackathon-mgmt-dev-secret-2026")

ADMIN_EMAIL = "admin123@gmail.com"
ADMIN_PASSWORD = "admin123"


def parse_sql_datetime(value: str) -> str:
    """Convert HTML datetime-local strings (YYYY-MM-DDTHH:MM) to SQL-safe YYYY-MM-DD HH:MM:SS."""
    cleaned = value.strip()
    try:
        return datetime.fromisoformat(cleaned).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return cleaned.replace("T", " ")


def db_error_message(exc: Exception) -> str:
    """Extract a readable SQL Server error message from a pyodbc exception."""
    if pyodbc is not None and isinstance(exc, pyodbc.Error) and len(exc.args) > 1:
        msg = str(exc.args[1])
        if "[SQL Server]" in msg:
            return msg.split("[SQL Server]")[-1].strip()
        return msg
    return str(exc)


_db_initialized = False


def ensure_web_tables(conn) -> None:
    """Ensure all required Phase 1/2 tables, columns, views, and procedures exist."""
    global _db_initialized
    if _db_initialized:
        return
    if is_cloud_sqlite():
        _db_initialized = True
        return

    cur = conn.cursor()
    cur.execute(
        """
        IF OBJECT_ID('dbo.Registrations', 'U') IS NULL
        CREATE TABLE dbo.Registrations (
            RegistrationID INT IDENTITY(1,1) PRIMARY KEY,
            UserID         INT NOT NULL REFERENCES dbo.Users(UserID),
            HackathonID    INT NOT NULL REFERENCES dbo.Hackathons(HackathonID),
            RegisteredOn   DATETIME NOT NULL DEFAULT (GETDATE()),
            CONSTRAINT UQ_Registrations_User_Hack UNIQUE (UserID, HackathonID)
        );

        IF OBJECT_ID('dbo.Mentors', 'U') IS NULL
        CREATE TABLE dbo.Mentors (
            MentorID    INT IDENTITY(1,1) PRIMARY KEY,
            UserID      INT NOT NULL REFERENCES dbo.Users(UserID),
            HackathonID INT NOT NULL REFERENCES dbo.Hackathons(HackathonID),
            CONSTRAINT UQ_Mentors_User_Hack UNIQUE (UserID, HackathonID)
        );

        IF OBJECT_ID('dbo.Judges', 'U') IS NULL
        CREATE TABLE dbo.Judges (
            JudgeID     INT IDENTITY(1,1) PRIMARY KEY,
            UserID      INT NOT NULL REFERENCES dbo.Users(UserID),
            HackathonID INT NOT NULL REFERENCES dbo.Hackathons(HackathonID),
            CONSTRAINT UQ_Judges_User_Hack UNIQUE (UserID, HackathonID)
        );

        IF OBJECT_ID('dbo.Awards', 'U') IS NULL
        CREATE TABLE dbo.Awards (
            AwardID      INT IDENTITY(1,1) PRIMARY KEY,
            HackathonID  INT NOT NULL REFERENCES dbo.Hackathons(HackathonID),
            SubmissionID INT NOT NULL REFERENCES dbo.Submissions(SubmissionID),
            AwardTitle   VARCHAR(100) NOT NULL DEFAULT ('Winner'),
            CONSTRAINT UQ_Awards_Hack_Sub UNIQUE (HackathonID, SubmissionID)
        );

        IF COL_LENGTH('dbo.Evaluations', 'JudgeID') IS NULL
        BEGIN
            ALTER TABLE dbo.Evaluations ADD JudgeID INT NULL;
            ALTER TABLE dbo.Evaluations ADD CONSTRAINT FK_Evaluations_Judges FOREIGN KEY (JudgeID) REFERENCES dbo.Judges(JudgeID);
        END;

        IF COL_LENGTH('dbo.Evaluations', 'Feedback') IS NULL
            ALTER TABLE dbo.Evaluations ADD Feedback VARCHAR(500) NULL;

        IF OBJECT_ID('dbo.HackathonReactions', 'U') IS NULL
        CREATE TABLE dbo.HackathonReactions (
            ReactionID   INT IDENTITY(1,1) PRIMARY KEY,
            HackathonID  INT NOT NULL REFERENCES dbo.Hackathons(HackathonID) ON DELETE CASCADE,
            UserID       INT NOT NULL REFERENCES dbo.Users(UserID) ON DELETE CASCADE,
            ReactionType VARCHAR(10) NOT NULL CHECK (ReactionType IN ('Like', 'Dislike')),
            CreatedOn    DATETIME NOT NULL DEFAULT (GETDATE()),
            CONSTRAINT UQ_HackReactions_Hack_User UNIQUE (HackathonID, UserID)
        );

        IF OBJECT_ID('dbo.HackathonComments', 'U') IS NULL
        CREATE TABLE dbo.HackathonComments (
            CommentID   INT IDENTITY(1,1) PRIMARY KEY,
            HackathonID INT NOT NULL REFERENCES dbo.Hackathons(HackathonID) ON DELETE CASCADE,
            UserID      INT NOT NULL REFERENCES dbo.Users(UserID) ON DELETE CASCADE,
            CommentText VARCHAR(1000) NOT NULL,
            CreatedOn   DATETIME NOT NULL DEFAULT (GETDATE())
        );

        IF NOT EXISTS (SELECT 1 FROM dbo.Users WHERE Email = 'admin123@gmail.com')
        INSERT INTO dbo.Users (FullName, Email, PasswordHash, UserRole)
        VALUES ('System Admin', 'admin123@gmail.com', 'admin123', 'Admin');
        """
    )
    conn.commit()

    # Ensure stored procedures & reporting views exist (each in its own batch)
    cur.execute(
        """
        CREATE OR ALTER PROCEDURE dbo.sp_CreateTeamWithCaptain
            @TeamName    VARCHAR(100),
            @HackathonID INT,
            @CaptainID   INT
        AS
        BEGIN
            SET NOCOUNT ON;
            BEGIN TRY
                BEGIN TRANSACTION;
                INSERT INTO dbo.Teams (TeamName, HackathonID, CreatedBy, TeamStatus)
                VALUES (@TeamName, @HackathonID, @CaptainID, 'Open');
                DECLARE @NewTeamID INT = SCOPE_IDENTITY();
                INSERT INTO dbo.TeamMembers (TeamID, UserID, MemberRole)
                VALUES (@NewTeamID, @CaptainID, 'Captain');
                COMMIT TRANSACTION;
                SELECT @NewTeamID AS CreatedTeamID;
            END TRY
            BEGIN CATCH
                IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
                THROW;
            END CATCH
        END;
        """
    )
    cur.execute(
        """
        CREATE OR ALTER PROCEDURE dbo.sp_AddTeamMember
            @TeamID     INT,
            @UserID     INT,
            @MemberRole VARCHAR(30) = 'Member'
        AS
        BEGIN
            SET NOCOUNT ON;
            BEGIN TRY
                BEGIN TRANSACTION;
                DECLARE @CurrentMembers INT, @MaxSize INT;
                SELECT @MaxSize = h.MaxTeamSize
                FROM dbo.Teams AS t
                INNER JOIN dbo.Hackathons AS h ON t.HackathonID = h.HackathonID
                WHERE t.TeamID = @TeamID;
                IF @MaxSize IS NULL
                    RAISERROR('Team not found or maximum team size is not configured.', 16, 1);
                SELECT @CurrentMembers = COUNT(*) FROM dbo.TeamMembers WHERE TeamID = @TeamID;
                IF @CurrentMembers >= @MaxSize
                    RAISERROR('Team is already full. Member not added.', 16, 1);
                INSERT INTO dbo.TeamMembers (TeamID, UserID, MemberRole)
                VALUES (@TeamID, @UserID, @MemberRole);
                COMMIT TRANSACTION;
            END TRY
            BEGIN CATCH
                IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
                THROW;
            END CATCH
        END;
        """
    )
    cur.execute(
        """
        CREATE OR ALTER PROCEDURE dbo.sp_SubmitEvaluation
            @SubmissionID INT,
            @JudgeID      INT,
            @IdeaScore    DECIMAL(4,2),
            @TechScore    DECIMAL(4,2),
            @DemoScore    DECIMAL(4,2),
            @Feedback     VARCHAR(500) = NULL
        AS
        BEGIN
            SET NOCOUNT ON;
            BEGIN TRY
                BEGIN TRANSACTION;
                INSERT INTO dbo.Evaluations (SubmissionID, JudgeID, IdeaScore, TechScore, DemoScore, Feedback)
                VALUES (@SubmissionID, @JudgeID, @IdeaScore, @TechScore, @DemoScore, @Feedback);
                COMMIT TRANSACTION;
            END TRY
            BEGIN CATCH
                IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
                THROW;
            END CATCH
        END;
        """
    )
    cur.execute(
        """
        CREATE OR ALTER VIEW dbo.vw_MonthlyEventStats AS
        SELECT
            YEAR(h.StartDate)  AS EventYear,
            MONTH(h.StartDate) AS EventMonth,
            COUNT(DISTINCT h.HackathonID)    AS TotalHackathons,
            COUNT(DISTINCT r.RegistrationID) AS TotalRegistrations,
            COUNT(DISTINCT t.TeamID)         AS TotalTeams,
            COUNT(DISTINCT s.SubmissionID)   AS TotalSubmissions
        FROM dbo.Hackathons AS h
        LEFT JOIN dbo.Registrations AS r ON h.HackathonID = r.HackathonID
        LEFT JOIN dbo.Teams         AS t ON h.HackathonID = t.HackathonID
        LEFT JOIN dbo.Submissions   AS s ON t.TeamID      = s.TeamID
        GROUP BY YEAR(h.StartDate), MONTH(h.StartDate);
        """
    )
    cur.execute(
        """
        CREATE OR ALTER VIEW dbo.vw_MostActiveParticipants AS
        SELECT
            u.UserID, u.FullName, u.Email,
            COUNT(DISTINCT r.HackathonID) AS HackathonsRegistered,
            COUNT(DISTINCT tm.TeamID)     AS TeamsJoined
        FROM dbo.Users AS u
        LEFT JOIN dbo.Registrations AS r  ON u.UserID = r.UserID
        LEFT JOIN dbo.TeamMembers   AS tm ON u.UserID = tm.UserID
        WHERE u.UserRole = 'Participant'
        GROUP BY u.UserID, u.FullName, u.Email;
        """
    )
    cur.execute(
        """
        CREATE OR ALTER VIEW dbo.vw_WinnerHistory AS
        SELECT
            h.Title AS Hackathon, h.StartDate, a.AwardTitle, t.TeamName, s.ProjectTitle,
            CAST(AVG((e.IdeaScore + e.TechScore + e.DemoScore) / 3.0) AS DECIMAL(4,2)) AS AvgScore
        FROM dbo.Awards AS a
        INNER JOIN dbo.Hackathons  AS h ON a.HackathonID  = h.HackathonID
        INNER JOIN dbo.Submissions AS s ON a.SubmissionID = s.SubmissionID
        INNER JOIN dbo.Teams       AS t ON s.TeamID       = t.TeamID
        LEFT  JOIN dbo.Evaluations AS e ON s.SubmissionID = e.SubmissionID
        GROUP BY h.Title, h.StartDate, a.AwardTitle, t.TeamName, s.ProjectTitle;
        """
    )
    conn.commit()
    _db_initialized = True


def verify_password(stored_hash: str, plain_password: str) -> bool:
    """Verify either a Werkzeug password hash or legacy plain/sample password."""
    if stored_hash.startswith(("scrypt:", "pbkdf2:")):
        return check_password_hash(stored_hash, plain_password)
    return stored_hash == plain_password


@app.context_processor
def inject_user():
    return {"current_user": session.get("user")}


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login", next=request.path))
        return view_func(*args, **kwargs)

    return wrapped


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        user = session.get("user")
        if not user or user.get("Email", "").lower() != ADMIN_EMAIL:
            abort(404)
        return view_func(*args, **kwargs)

    return wrapped


@app.errorhandler(404)
def page_not_found(_err):
    return render_template("404.html"), 404


# ------------------------------------------------------------------------------
# Public Pages: Home, Hackathons, Hackathon Detail, Services, Contact
# ------------------------------------------------------------------------------
@app.route("/")
def home():
    hackathons, leaders, stats = [], [], {"hackathons": 0, "teams": 0, "submissions": 0, "users": 0}
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "SELECT TOP 6 HackathonID, Title, StartDate, EndDate, Venue, MaxTeamSize, Status "
                "FROM dbo.Hackathons ORDER BY StartDate DESC"
            )
            hackathons = rows_to_dicts(cur)

            cur.execute(
                "SELECT TOP 5 Hackathon, TeamName, ProjectTitle, AvgScore "
                "FROM dbo.vw_Leaderboard ORDER BY AvgScore DESC"
            )
            leaders = rows_to_dicts(cur)

            cur.execute(
                "SELECT "
                "(SELECT COUNT(*) FROM dbo.Hackathons) AS hackathons, "
                "(SELECT COUNT(*) FROM dbo.Teams) AS teams, "
                "(SELECT COUNT(*) FROM dbo.Submissions) AS submissions, "
                "(SELECT COUNT(*) FROM dbo.Users) AS users"
            )
            row = cur.fetchone()
            if row:
                stats = {
                    "hackathons": row.hackathons,
                    "teams": row.teams,
                    "submissions": row.submissions,
                    "users": row.users,
                }
    except Exception as exc:
        flash(f"Database notice: {db_error_message(exc)}", "error")

    return render_template("home.html", hackathons=hackathons, leaders=leaders, stats=stats)


@app.route("/hackathons")
def hackathons_list():
    status_filter = request.args.get("status", "").strip()
    search = request.args.get("q", "").strip()
    items = []
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            query = (
                "SELECT h.HackathonID, h.Title, h.StartDate, h.EndDate, h.Venue, h.MaxTeamSize, h.Status, "
                "  (SELECT COUNT(*) FROM dbo.Teams t WHERE t.HackathonID = h.HackathonID) AS TeamCount, "
                "  (SELECT COUNT(*) FROM dbo.HackathonReactions r WHERE r.HackathonID = h.HackathonID AND r.ReactionType = 'Like') AS Likes, "
                "  (SELECT COUNT(*) FROM dbo.HackathonComments c WHERE c.HackathonID = h.HackathonID) AS Comments "
                "FROM dbo.Hackathons h WHERE 1=1 "
            )
            params = []
            if status_filter:
                query += "AND h.Status = ? "
                params.append(status_filter)
            if search:
                query += "AND (h.Title LIKE ? OR h.Venue LIKE ?) "
                params.extend([f"%{search}%", f"%{search}%"])
            query += "ORDER BY h.StartDate DESC"
            cur.execute(query, params)
            items = rows_to_dicts(cur)
    except Exception as exc:
        flash(db_error_message(exc), "error")

    return render_template(
        "hackathons.html",
        hackathons=items,
        status_filter=status_filter,
        search=search,
    )


@app.route("/hackathon/<int:hackathon_id>")
@app.route("/hackthon/<int:hackathon_id>")
def hackathon_detail(hackathon_id: int):
    user = session.get("user")
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "SELECT HackathonID, Title, StartDate, EndDate, Venue, MaxTeamSize, Status "
                "FROM dbo.Hackathons WHERE HackathonID = ?",
                (hackathon_id,),
            )
            rows = rows_to_dicts(cur)
            if not rows:
                abort(404)
            hackathon = rows[0]

            cur.execute(
                "SELECT t.TeamID, t.TeamName, t.TeamStatus, COUNT(tm.MemberID) AS MemberCount "
                "FROM dbo.Teams t "
                "LEFT JOIN dbo.TeamMembers tm ON t.TeamID = tm.TeamID "
                "WHERE t.HackathonID = ? "
                "GROUP BY t.TeamID, t.TeamName, t.TeamStatus",
                (hackathon_id,),
            )
            teams = rows_to_dicts(cur)

            cur.execute("EXEC dbo.sp_GetLeaderboard @HackathonID = ?", (hackathon_id,))
            leaderboard = rows_to_dicts(cur)

            cur.execute(
                "SELECT "
                "  SUM(CASE WHEN ReactionType = 'Like' THEN 1 ELSE 0 END) AS Likes, "
                "  SUM(CASE WHEN ReactionType = 'Dislike' THEN 1 ELSE 0 END) AS Dislikes "
                "FROM dbo.HackathonReactions WHERE HackathonID = ?",
                (hackathon_id,),
            )
            react_row = cur.fetchone()
            reactions = {
                "Likes": (react_row.Likes or 0) if react_row else 0,
                "Dislikes": (react_row.Dislikes or 0) if react_row else 0,
            }

            user_reaction = None
            if user:
                cur.execute(
                    "SELECT ReactionType FROM dbo.HackathonReactions WHERE HackathonID = ? AND UserID = ?",
                    (hackathon_id, user["UserID"]),
                )
                ur = cur.fetchone()
                if ur:
                    user_reaction = ur.ReactionType

            cur.execute(
                "SELECT c.CommentID, c.CommentText, c.CreatedOn, u.FullName, u.UserRole "
                "FROM dbo.HackathonComments c "
                "INNER JOIN dbo.Users u ON c.UserID = u.UserID "
                "WHERE c.HackathonID = ? ORDER BY c.CreatedOn DESC",
                (hackathon_id,),
            )
            comments = rows_to_dicts(cur)

            return render_template(
                "hackathon_detail.html",
                hackathon=hackathon,
                teams=teams,
                leaderboard=leaderboard,
                reactions=reactions,
                user_reaction=user_reaction,
                comments=comments,
            )
    except Exception as exc:
        if getattr(exc, "code", None) == 404:
            raise
        flash(db_error_message(exc), "error")
        return redirect(url_for("hackathons_list"))


@app.route("/hackathon/<int:hackathon_id>/react", methods=["POST"])
@login_required
def react_hackathon(hackathon_id: int):
    reaction_type = request.form.get("reaction", "")
    if reaction_type not in ("Like", "Dislike"):
        flash("Invalid reaction.", "error")
        return redirect(url_for("hackathon_detail", hackathon_id=hackathon_id))

    user_id = session["user"]["UserID"]
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "SELECT ReactionType FROM dbo.HackathonReactions WHERE HackathonID = ? AND UserID = ?",
                (hackathon_id, user_id),
            )
            existing = cur.fetchone()
            if existing and existing.ReactionType == reaction_type:
                cur.execute(
                    "DELETE FROM dbo.HackathonReactions WHERE HackathonID = ? AND UserID = ?",
                    (hackathon_id, user_id),
                )
            elif existing:
                cur.execute(
                    "UPDATE dbo.HackathonReactions SET ReactionType = ?, CreatedOn = GETDATE() "
                    "WHERE HackathonID = ? AND UserID = ?",
                    (reaction_type, hackathon_id, user_id),
                )
            else:
                cur.execute(
                    "INSERT INTO dbo.HackathonReactions (HackathonID, UserID, ReactionType) VALUES (?, ?, ?)",
                    (hackathon_id, user_id, reaction_type),
                )
            conn.commit()
    except Exception as exc:
        flash(db_error_message(exc), "error")

    return redirect(url_for("hackathon_detail", hackathon_id=hackathon_id))


@app.route("/hackathon/<int:hackathon_id>/comment", methods=["POST"])
@login_required
def comment_hackathon(hackathon_id: int):
    comment_text = request.form.get("comment_text", "").strip()
    if not comment_text:
        flash("Comment cannot be empty.", "error")
        return redirect(url_for("hackathon_detail", hackathon_id=hackathon_id))

    user_id = session["user"]["UserID"]
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO dbo.HackathonComments (HackathonID, UserID, CommentText) VALUES (?, ?, ?)",
                (hackathon_id, user_id, comment_text),
            )
            conn.commit()
            flash("Comment posted.", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")

    return redirect(url_for("hackathon_detail", hackathon_id=hackathon_id))


@app.route("/services")
def services():
    return render_template("services.html")


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        flash(f"Thank you {name or 'there'}! Your message has been received.", "success")
        return redirect(url_for("contact"))
    return render_template("contact.html")


# ------------------------------------------------------------------------------
# Auth: Login, Signup, Logout
# ------------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        try:
            with get_connection() as conn:
                ensure_web_tables(conn)
                cur = conn.cursor()

                # Special admin credential check
                if email == ADMIN_EMAIL and password == ADMIN_PASSWORD:
                    cur.execute(
                        "SELECT UserID, FullName, Email, UserRole FROM dbo.Users WHERE Email = ?",
                        (ADMIN_EMAIL,),
                    )
                    admin_row = cur.fetchone()
                    session["user"] = {
                        "UserID": admin_row.UserID,
                        "FullName": admin_row.FullName,
                        "Email": admin_row.Email,
                        "UserRole": "Admin",
                        "is_admin": True,
                    }
                    flash("Logged in as Admin.", "success")
                    return redirect(url_for("admin_panel"))

                cur.execute(
                    "SELECT UserID, FullName, Email, PasswordHash, UserRole FROM dbo.Users WHERE Email = ?",
                    (email,),
                )
                user_row = cur.fetchone()
                if not user_row or not verify_password(user_row.PasswordHash, password):
                    flash("Invalid email or password.", "error")
                    return render_template("login.html")

                is_admin = user_row.Email.lower() == ADMIN_EMAIL
                session["user"] = {
                    "UserID": user_row.UserID,
                    "FullName": user_row.FullName,
                    "Email": user_row.Email,
                    "UserRole": "Admin" if is_admin else user_row.UserRole,
                    "is_admin": is_admin,
                }
                flash(f"Welcome back, {user_row.FullName}!", "success")
                next_url = request.args.get("next")
                if next_url and next_url.startswith("/"):
                    return redirect(next_url)
                return redirect(url_for("admin_panel" if is_admin else "dashboard"))
        except Exception as exc:
            flash(db_error_message(exc), "error")

    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "Participant")
        if role not in ("Participant", "Mentor", "Judge"):
            role = "Participant"

        if email == ADMIN_EMAIL:
            flash("This email is reserved.", "error")
            return render_template("signup.html")

        try:
            with get_connection() as conn:
                ensure_web_tables(conn)
                cur = conn.cursor()
                pw_hash = generate_password_hash(password)
                cur.execute(
                    "INSERT INTO dbo.Users (FullName, Email, PasswordHash, UserRole) VALUES (?, ?, ?, ?)",
                    (full_name, email, pw_hash, role),
                )
                conn.commit()
                cur.execute(
                    "SELECT UserID, FullName, Email, UserRole FROM dbo.Users WHERE Email = ?",
                    (email,),
                )
                u = cur.fetchone()
                session["user"] = {
                    "UserID": u.UserID,
                    "FullName": u.FullName,
                    "Email": u.Email,
                    "UserRole": u.UserRole,
                    "is_admin": False,
                }
                flash("Account created! Welcome to your dashboard.", "success")
                return redirect(url_for("dashboard"))
        except Exception as exc:
            flash(db_error_message(exc), "error")

    return render_template("signup.html")


@app.route("/logout")
def logout():
    session.pop("user", None)
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))


# ------------------------------------------------------------------------------
# Submit Hackathon / Project Page
# ------------------------------------------------------------------------------
@app.route("/submit", methods=["GET", "POST"])
@login_required
def submit_page():
    user = session["user"]
    if request.method == "POST":
        submit_type = request.form.get("submit_type", "hackathon")
        try:
            with get_connection() as conn:
                cur = conn.cursor()
                if submit_type == "hackathon":
                    cur.execute(
                        "INSERT INTO dbo.Hackathons (Title, StartDate, EndDate, Venue, MaxTeamSize, Status) "
                        "VALUES (?, ?, ?, ?, ?, 'Upcoming')",
                        (
                            request.form["Title"],
                            parse_sql_datetime(request.form["StartDate"]),
                            parse_sql_datetime(request.form["EndDate"]),
                            request.form.get("Venue", "Online"),
                            int(request.form.get("MaxTeamSize", 4)),
                        ),
                    )
                    conn.commit()
                    flash("Hackathon submitted and listed!", "success")
                    return redirect(url_for("hackathons_list"))
                else:
                    cur.execute(
                        "INSERT INTO dbo.Submissions (TeamID, ProjectTitle, ProjectLink) VALUES (?, ?, ?)",
                        (
                            int(request.form["TeamID"]),
                            request.form["ProjectTitle"],
                            request.form.get("ProjectLink", ""),
                        ),
                    )
                    conn.commit()
                    flash("Project submitted successfully!", "success")
                    return redirect(url_for("dashboard"))
        except Exception as exc:
            flash(db_error_message(exc), "error")

    teams = []
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT t.TeamID, t.TeamName, h.Title AS Hackathon "
                "FROM dbo.Teams t INNER JOIN dbo.Hackathons h ON t.HackathonID = h.HackathonID "
                "ORDER BY t.TeamID DESC"
            )
            teams = rows_to_dicts(cur)
    except Exception:
        pass

    return render_template("submit.html", teams=teams, user=user)


# ------------------------------------------------------------------------------
# User Dashboard: Create/Manage Hackathons, Teams, and Project Submissions
# ------------------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    user = session["user"]
    hackathons, my_teams, my_submissions, all_users = [], [], [], []
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT HackathonID, Title, StartDate, EndDate, Venue, MaxTeamSize, Status "
                "FROM dbo.Hackathons ORDER BY StartDate DESC"
            )
            hackathons = rows_to_dicts(cur)

            cur.execute(
                "SELECT DISTINCT t.TeamID, t.TeamName, h.Title AS Hackathon, h.MaxTeamSize, t.TeamStatus, "
                "  (SELECT COUNT(*) FROM dbo.TeamMembers tm2 WHERE tm2.TeamID = t.TeamID) AS MemberCount "
                "FROM dbo.Teams t "
                "INNER JOIN dbo.Hackathons h ON t.HackathonID = h.HackathonID "
                "LEFT JOIN dbo.TeamMembers tm ON t.TeamID = tm.TeamID "
                "WHERE t.CreatedBy = ? OR tm.UserID = ? "
                "ORDER BY t.TeamID DESC",
                (user["UserID"], user["UserID"]),
            )
            my_teams = rows_to_dicts(cur)

            cur.execute(
                "SELECT s.SubmissionID, s.ProjectTitle, s.ProjectLink, t.TeamName, h.Title AS Hackathon "
                "FROM dbo.Submissions s "
                "INNER JOIN dbo.Teams t ON s.TeamID = t.TeamID "
                "INNER JOIN dbo.Hackathons h ON t.HackathonID = h.HackathonID "
                "WHERE t.CreatedBy = ? OR EXISTS ("
                "  SELECT 1 FROM dbo.TeamMembers tm WHERE tm.TeamID = t.TeamID AND tm.UserID = ?"
                ") ORDER BY s.SubmissionID DESC",
                (user["UserID"], user["UserID"]),
            )
            my_submissions = rows_to_dicts(cur)

            cur.execute("SELECT UserID, FullName, UserRole FROM dbo.Users ORDER BY FullName")
            all_users = rows_to_dicts(cur)
    except Exception as exc:
        flash(db_error_message(exc), "error")

    return render_template(
        "dashboard.html",
        hackathons=hackathons,
        my_teams=my_teams,
        my_submissions=my_submissions,
        all_users=all_users,
    )


@app.route("/dashboard/team/create", methods=["POST"])
@login_required
def dashboard_create_team():
    user = session["user"]
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "EXEC dbo.sp_CreateTeamWithCaptain @TeamName = ?, @HackathonID = ?, @CaptainID = ?",
                (request.form["TeamName"], int(request.form["HackathonID"]), user["UserID"]),
            )
            conn.commit()
            flash("Team created and you were assigned as Captain!", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")
    return redirect(url_for("dashboard"))


@app.route("/dashboard/team/add-member", methods=["POST"])
@login_required
def dashboard_add_member():
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "EXEC dbo.sp_AddTeamMember @TeamID = ?, @UserID = ?, @MemberRole = 'Member'",
                (int(request.form["TeamID"]), int(request.form["UserID"])),
            )
            conn.commit()
            flash("Member added to team!", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")
    return redirect(url_for("dashboard"))


@app.route("/dashboard/submission/delete/<int:submission_id>", methods=["POST"])
@login_required
def dashboard_delete_submission(submission_id: int):
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM dbo.Evaluations WHERE SubmissionID = ?", (submission_id,))
            cur.execute("DELETE FROM dbo.Awards WHERE SubmissionID = ?", (submission_id,))
            cur.execute("DELETE FROM dbo.Submissions WHERE SubmissionID = ?", (submission_id,))
            conn.commit()
            flash("Submission deleted (logged in ActivityLog).", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")
    return redirect(url_for("dashboard"))


# ------------------------------------------------------------------------------
# Admin Panel (/admin): 404 for anyone except admin123@gmail.com
# ------------------------------------------------------------------------------
@app.route("/admin")
@admin_required
def admin_panel():
    active_tab = request.args.get("tab", "overview")
    hackathons, submissions, judges, logs, monthly, active, winners, all_users, teams = (
        [], [], [], [], [], [], [], [], []
    )
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute("SELECT HackathonID, Title, StartDate, EndDate, Venue, MaxTeamSize, Status FROM dbo.Hackathons ORDER BY HackathonID DESC")
            hackathons = rows_to_dicts(cur)

            cur.execute(
                "SELECT s.SubmissionID, s.ProjectTitle, s.ProjectLink, t.TeamName, h.HackathonID, h.Title AS Hackathon "
                "FROM dbo.Submissions s "
                "INNER JOIN dbo.Teams t ON s.TeamID = t.TeamID "
                "INNER JOIN dbo.Hackathons h ON t.HackathonID = h.HackathonID "
                "ORDER BY s.SubmissionID DESC"
            )
            submissions = rows_to_dicts(cur)

            cur.execute(
                "SELECT j.JudgeID, u.FullName, h.Title AS Hackathon "
                "FROM dbo.Judges j INNER JOIN dbo.Users u ON j.UserID = u.UserID "
                "INNER JOIN dbo.Hackathons h ON j.HackathonID = h.HackathonID"
            )
            judges = rows_to_dicts(cur)

            cur.execute("SELECT UserID, FullName, Email, UserRole, DateJoined FROM dbo.Users ORDER BY UserID DESC")
            all_users = rows_to_dicts(cur)

            cur.execute(
                "SELECT t.TeamID, t.TeamName, h.Title AS Hackathon, t.TeamStatus, COUNT(tm.MemberID) AS MemberCount "
                "FROM dbo.Teams t INNER JOIN dbo.Hackathons h ON t.HackathonID = h.HackathonID "
                "LEFT JOIN dbo.TeamMembers tm ON t.TeamID = tm.TeamID "
                "GROUP BY t.TeamID, t.TeamName, h.Title, t.TeamStatus ORDER BY t.TeamID DESC"
            )
            teams = rows_to_dicts(cur)

            cur.execute("SELECT TOP 20 LogID, TableName, ActionDone, RecordID, ChangedOn FROM dbo.ActivityLog ORDER BY LogID DESC")
            logs = rows_to_dicts(cur)

            cur.execute("SELECT * FROM dbo.vw_MonthlyEventStats ORDER BY EventYear DESC, EventMonth DESC")
            monthly = rows_to_dicts(cur)

            cur.execute("SELECT * FROM dbo.vw_MostActiveParticipants ORDER BY HackathonsRegistered DESC")
            active = rows_to_dicts(cur)

            cur.execute("SELECT * FROM dbo.vw_WinnerHistory ORDER BY StartDate DESC")
            winners = rows_to_dicts(cur)
    except Exception as exc:
        flash(db_error_message(exc), "error")

    return render_template(
        "admin.html",
        active_tab=active_tab,
        hackathons=hackathons,
        submissions=submissions,
        judges=judges,
        all_users=all_users,
        teams=teams,
        logs=logs,
        monthly=monthly,
        active=active,
        winners=winners,
    )


@app.route("/admin/judge/assign", methods=["POST"])
@admin_required
def admin_assign_judge():
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO dbo.Judges (UserID, HackathonID) VALUES (?, ?)",
                (int(request.form["UserID"]), int(request.form["HackathonID"])),
            )
            conn.commit()
            flash("Judge assigned to hackathon!", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")
    return redirect(url_for("admin_panel", tab="users"))


@app.route("/admin/hackathon/status", methods=["POST"])
@admin_required
def admin_update_hackathon_status():
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE dbo.Hackathons SET Status = ? WHERE HackathonID = ?",
                (request.form["Status"], int(request.form["HackathonID"])),
            )
            conn.commit()
            flash("Hackathon status updated.", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")
    return redirect(url_for("admin_panel", tab="hackathons"))


@app.route("/admin/evaluate", methods=["POST"])
@admin_required
def admin_evaluate():
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "EXEC dbo.sp_SubmitEvaluation @SubmissionID = ?, @JudgeID = ?, "
                "@IdeaScore = ?, @TechScore = ?, @DemoScore = ?, @Feedback = ?",
                (
                    int(request.form["SubmissionID"]),
                    int(request.form["JudgeID"]),
                    float(request.form["IdeaScore"]),
                    float(request.form["TechScore"]),
                    float(request.form["DemoScore"]),
                    request.form.get("Feedback", ""),
                ),
            )
            conn.commit()
            flash("Evaluation recorded!", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")
    return redirect(url_for("admin_panel", tab="projects"))


@app.route("/admin/award", methods=["POST"])
@admin_required
def admin_award():
    try:
        with get_connection() as conn:
            ensure_web_tables(conn)
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO dbo.Awards (HackathonID, SubmissionID, AwardTitle) VALUES (?, ?, ?)",
                (
                    int(request.form["HackathonID"]),
                    int(request.form["SubmissionID"]),
                    request.form.get("AwardTitle", "1st Place"),
                ),
            )
            conn.commit()
            flash("Award assigned!", "success")
    except Exception as exc:
        flash(db_error_message(exc), "error")
    return redirect(url_for("admin_panel", tab="projects"))


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
