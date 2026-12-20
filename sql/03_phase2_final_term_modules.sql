/*
================================================================================
  Hackathon Management System - Phase 2 (Final Term) SQL Modules
  Covers all 5 planned modules from Table 2.5.1 of the Mid-Term Report:
    1. Indexes & Query Speed (Non-clustered indexes on foreign keys)
    2. Transactions & Error Handling (BEGIN TRAN + TRY...CATCH)
    3. Security & User Roles (Database roles & GRANT permissions)
    4. Report & Dashboard Views (Monthly stats, active participants, winners)
    5. Backup & Recovery (Full backup & restore verification script)
  Target: Microsoft SQL Server 2022 (SSMS 19)
================================================================================
*/

USE [HackathonManagement];
GO

--------------------------------------------------------------------------------
-- MODULE 1: Non-Clustered Indexes & Query Speed
-- Purpose: SQL Server auto-indexes PKs and UNIQUE constraints, not Foreign Keys.
--          These indexes speed up JOINs and WHERE filters on FK columns.
--------------------------------------------------------------------------------
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Teams_HackathonID' AND object_id = OBJECT_ID('dbo.Teams'))
    CREATE NONCLUSTERED INDEX IX_Teams_HackathonID ON dbo.Teams (HackathonID);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_TeamMembers_TeamID' AND object_id = OBJECT_ID('dbo.TeamMembers'))
    CREATE NONCLUSTERED INDEX IX_TeamMembers_TeamID ON dbo.TeamMembers (TeamID);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_TeamMembers_UserID' AND object_id = OBJECT_ID('dbo.TeamMembers'))
    CREATE NONCLUSTERED INDEX IX_TeamMembers_UserID ON dbo.TeamMembers (UserID);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Submissions_TeamID' AND object_id = OBJECT_ID('dbo.Submissions'))
    CREATE NONCLUSTERED INDEX IX_Submissions_TeamID ON dbo.Submissions (TeamID);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Evaluations_SubmissionID' AND object_id = OBJECT_ID('dbo.Evaluations'))
    CREATE NONCLUSTERED INDEX IX_Evaluations_SubmissionID ON dbo.Evaluations (SubmissionID);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Registrations_HackathonID' AND object_id = OBJECT_ID('dbo.Registrations'))
    CREATE NONCLUSTERED INDEX IX_Registrations_HackathonID ON dbo.Registrations (HackathonID);
GO

--------------------------------------------------------------------------------
-- MODULE 2: Transactions & Error Handling (ACID + TRY...CATCH)
--------------------------------------------------------------------------------

-- 2a. Upgrade sp_AddTeamMember with BEGIN TRANSACTION and TRY...CATCH
CREATE OR ALTER PROCEDURE dbo.sp_AddTeamMember
    @TeamID     INT,
    @UserID     INT,
    @MemberRole VARCHAR(30) = 'Member'
AS
BEGIN
    SET NOCOUNT ON;

    BEGIN TRY
        BEGIN TRANSACTION;

        DECLARE @CurrentMembers INT;
        DECLARE @MaxSize INT;

        SELECT @MaxSize = h.MaxTeamSize
        FROM dbo.Teams AS t
        INNER JOIN dbo.Hackathons AS h
            ON t.HackathonID = h.HackathonID
        WHERE t.TeamID = @TeamID;

        IF @MaxSize IS NULL
        BEGIN
            RAISERROR('Team not found or maximum team size is not configured.', 16, 1);
        END;

        SELECT @CurrentMembers = COUNT(*)
        FROM dbo.TeamMembers
        WHERE TeamID = @TeamID;

        IF @CurrentMembers >= @MaxSize
        BEGIN
            RAISERROR('Team is already full. Member not added.', 16, 1);
        END;

        INSERT INTO dbo.TeamMembers (TeamID, UserID, MemberRole)
        VALUES (@TeamID, @UserID, @MemberRole);

        COMMIT TRANSACTION;
        PRINT 'Member added successfully.';
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH
END;
GO

-- 2b. Atomic Team Creation + Captain Assignment (all-or-nothing)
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
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH
END;
GO

-- 2c. Submit Judge Evaluation safely inside a transaction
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
        PRINT 'Evaluation recorded successfully.';
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH
END;
GO

--------------------------------------------------------------------------------
-- MODULE 3: Security & User Roles (Least-Privilege Access)
--------------------------------------------------------------------------------
IF DATABASE_PRINCIPAL_ID('Role_Organizer') IS NULL
    CREATE ROLE Role_Organizer;
GO

IF DATABASE_PRINCIPAL_ID('Role_Judge') IS NULL
    CREATE ROLE Role_Judge;
GO

IF DATABASE_PRINCIPAL_ID('Role_Participant') IS NULL
    CREATE ROLE Role_Participant;
GO

-- Organizer: full data management on schema + execute procedures
GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::dbo TO Role_Organizer;
GRANT EXECUTE ON SCHEMA::dbo TO Role_Organizer;
GO

-- Judge: view teams/submissions/leaderboard and score submissions
GRANT SELECT ON dbo.Hackathons     TO Role_Judge;
GRANT SELECT ON dbo.Teams          TO Role_Judge;
GRANT SELECT ON dbo.Submissions    TO Role_Judge;
GRANT SELECT ON dbo.vw_TeamDetails TO Role_Judge;
GRANT SELECT ON dbo.vw_Leaderboard TO Role_Judge;
GRANT SELECT, INSERT, UPDATE ON dbo.Evaluations TO Role_Judge;
GRANT EXECUTE ON dbo.sp_SubmitEvaluation TO Role_Judge;
GRANT EXECUTE ON dbo.sp_GetLeaderboard   TO Role_Judge;
GO

-- Participant: view events/teams/leaderboard, register, create/join teams, submit
-- (No direct SELECT on Evaluations or Users.PasswordHash)
GRANT SELECT ON dbo.Hackathons     TO Role_Participant;
GRANT SELECT ON dbo.Teams          TO Role_Participant;
GRANT SELECT ON dbo.vw_TeamDetails TO Role_Participant;
GRANT SELECT ON dbo.vw_Leaderboard TO Role_Participant;
GRANT SELECT, INSERT ON dbo.Registrations TO Role_Participant;
GRANT SELECT, INSERT ON dbo.Submissions   TO Role_Participant;
GRANT EXECUTE ON dbo.sp_AddTeamMember        TO Role_Participant;
GRANT EXECUTE ON dbo.sp_CreateTeamWithCaptain TO Role_Participant;
GRANT EXECUTE ON dbo.sp_GetLeaderboard       TO Role_Participant;
GO

/*
-- Optional: Create sample SQL Server Logins & Database Users to test roles in SSMS
-- (Replace passwords with your own strong passwords before running)
USE [master];
CREATE LOGIN [hackathon_judge]       WITH PASSWORD = N'StrongJudgePass!2026';
CREATE LOGIN [hackathon_participant] WITH PASSWORD = N'StrongPartPass!2026';
USE [HackathonManagement];
CREATE USER [hackathon_judge]       FOR LOGIN [hackathon_judge];
CREATE USER [hackathon_participant] FOR LOGIN [hackathon_participant];
ALTER ROLE Role_Judge       ADD MEMBER [hackathon_judge];
ALTER ROLE Role_Participant ADD MEMBER [hackathon_participant];
*/

--------------------------------------------------------------------------------
-- MODULE 4: Report & Dashboard Views (Advanced Aggregation)
--------------------------------------------------------------------------------

-- 4a. Monthly Event Statistics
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
GO

-- 4b. Most Active Participants
CREATE OR ALTER VIEW dbo.vw_MostActiveParticipants AS
SELECT
    u.UserID,
    u.FullName,
    u.Email,
    COUNT(DISTINCT r.HackathonID) AS HackathonsRegistered,
    COUNT(DISTINCT tm.TeamID)     AS TeamsJoined
FROM dbo.Users AS u
LEFT JOIN dbo.Registrations AS r  ON u.UserID = r.UserID
LEFT JOIN dbo.TeamMembers   AS tm ON u.UserID = tm.UserID
WHERE u.UserRole = 'Participant'
GROUP BY u.UserID, u.FullName, u.Email;
GO

-- 4c. Winner History
CREATE OR ALTER VIEW dbo.vw_WinnerHistory AS
SELECT
    h.Title AS Hackathon,
    h.StartDate,
    a.AwardTitle,
    t.TeamName,
    s.ProjectTitle,
    CAST(AVG((e.IdeaScore + e.TechScore + e.DemoScore) / 3.0) AS DECIMAL(4,2)) AS AvgScore
FROM dbo.Awards AS a
INNER JOIN dbo.Hackathons  AS h ON a.HackathonID  = h.HackathonID
INNER JOIN dbo.Submissions AS s ON a.SubmissionID = s.SubmissionID
INNER JOIN dbo.Teams       AS t ON s.TeamID       = t.TeamID
LEFT  JOIN dbo.Evaluations AS e ON s.SubmissionID = e.SubmissionID
GROUP BY h.Title, h.StartDate, a.AwardTitle, t.TeamName, s.ProjectTitle;
GO

--------------------------------------------------------------------------------
-- MODULE 5: Backup & Recovery (Run manually in SSMS when taking backups)
--------------------------------------------------------------------------------
/*
-- 5a. Take a Full Database Backup (ensure folder C:\SQLBackups exists first)
BACKUP DATABASE [HackathonManagement]
TO DISK = N'C:\SQLBackups\HackathonManagement_Full.bak'
WITH FORMAT, INIT, NAME = N'HackathonManagement-Full Database Backup';
GO

-- 5b. Verify Backup Integrity
RESTORE VERIFYONLY
FROM DISK = N'C:\SQLBackups\HackathonManagement_Full.bak';
GO

-- 5c. Practice Restoring onto a Copy of the Database
RESTORE FILELISTONLY FROM DISK = N'C:\SQLBackups\HackathonManagement_Full.bak';
GO
RESTORE DATABASE [HackathonManagement_Copy]
FROM DISK = N'C:\SQLBackups\HackathonManagement_Full.bak'
WITH MOVE N'HackathonManagement'     TO N'C:\SQLBackups\HackathonManagement_Copy.mdf',
     MOVE N'HackathonManagement_log' TO N'C:\SQLBackups\HackathonManagement_Copy_log.ldf',
     REPLACE;
GO
*/
