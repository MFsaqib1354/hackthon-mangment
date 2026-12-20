/*
================================================================================
  Hackathon Management System - Phase 1 Sync Script
  Purpose: Adds the remaining Phase 1 tables, columns, triggers, and sample data
           from the Mid-Term Report (ER Diagram & Section 2.3) that were not in
           HackathonManagement_Phase1.sql.
  Target:  Microsoft SQL Server 2022 (SSMS 19)
================================================================================
*/

USE [HackathonManagement];
GO

--------------------------------------------------------------------------------
-- 1. Missing Tables from ER Diagram (Figure 2.1.2 & Table 2.1.2)
--------------------------------------------------------------------------------

-- 1a. Registrations (links Users to Hackathons)
IF OBJECT_ID('dbo.Registrations', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.Registrations (
        RegistrationID INT IDENTITY(1,1) PRIMARY KEY,
        UserID         INT NOT NULL,
        HackathonID    INT NOT NULL,
        RegisteredOn   DATETIME NOT NULL CONSTRAINT DF_Registrations_RegisteredOn DEFAULT (GETDATE()),
        CONSTRAINT FK_Registrations_Users      FOREIGN KEY (UserID)      REFERENCES dbo.Users(UserID),
        CONSTRAINT FK_Registrations_Hackathons FOREIGN KEY (HackathonID) REFERENCES dbo.Hackathons(HackathonID),
        CONSTRAINT UQ_Registrations_User_Hack  UNIQUE (UserID, HackathonID)
    );
END;
GO

-- 1b. Mentors (Users acting as mentors in a Hackathon)
IF OBJECT_ID('dbo.Mentors', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.Mentors (
        MentorID    INT IDENTITY(1,1) PRIMARY KEY,
        UserID      INT NOT NULL,
        HackathonID INT NOT NULL,
        CONSTRAINT FK_Mentors_Users      FOREIGN KEY (UserID)      REFERENCES dbo.Users(UserID),
        CONSTRAINT FK_Mentors_Hackathons FOREIGN KEY (HackathonID) REFERENCES dbo.Hackathons(HackathonID),
        CONSTRAINT UQ_Mentors_User_Hack  UNIQUE (UserID, HackathonID)
    );
END;
GO

-- 1c. Judges (Users acting as judges in a Hackathon)
IF OBJECT_ID('dbo.Judges', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.Judges (
        JudgeID     INT IDENTITY(1,1) PRIMARY KEY,
        UserID      INT NOT NULL,
        HackathonID INT NOT NULL,
        CONSTRAINT FK_Judges_Users      FOREIGN KEY (UserID)      REFERENCES dbo.Users(UserID),
        CONSTRAINT FK_Judges_Hackathons FOREIGN KEY (HackathonID) REFERENCES dbo.Hackathons(HackathonID),
        CONSTRAINT UQ_Judges_User_Hack  UNIQUE (UserID, HackathonID)
    );
END;
GO

-- 1d. Awards (Winning positions of a Hackathon)
IF OBJECT_ID('dbo.Awards', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.Awards (
        AwardID      INT IDENTITY(1,1) PRIMARY KEY,
        HackathonID  INT NOT NULL,
        SubmissionID INT NOT NULL,
        AwardTitle   VARCHAR(100) NOT NULL CONSTRAINT DF_Awards_Title DEFAULT ('Winner'),
        CONSTRAINT FK_Awards_Hackathons  FOREIGN KEY (HackathonID)  REFERENCES dbo.Hackathons(HackathonID),
        CONSTRAINT FK_Awards_Submissions FOREIGN KEY (SubmissionID) REFERENCES dbo.Submissions(SubmissionID),
        CONSTRAINT UQ_Awards_Hack_Sub    UNIQUE (HackathonID, SubmissionID)
    );
END;
GO

--------------------------------------------------------------------------------
-- 2. Missing Columns on Evaluations (JudgeID & Feedback per ER Diagram)
--------------------------------------------------------------------------------
IF COL_LENGTH('dbo.Evaluations', 'JudgeID') IS NULL
BEGIN
    ALTER TABLE dbo.Evaluations ADD JudgeID INT NULL;
    ALTER TABLE dbo.Evaluations
        ADD CONSTRAINT FK_Evaluations_Judges FOREIGN KEY (JudgeID) REFERENCES dbo.Judges(JudgeID);
END;
GO

IF COL_LENGTH('dbo.Evaluations', 'Feedback') IS NULL
BEGIN
    ALTER TABLE dbo.Evaluations ADD Feedback VARCHAR(500) NULL;
END;
GO

--------------------------------------------------------------------------------
-- 3. Phase 1 Triggers (Section 2.3.6)
--------------------------------------------------------------------------------

-- 3a. trg_TeamFull: sets TeamStatus = 'Full' when team reaches MaxTeamSize
CREATE OR ALTER TRIGGER dbo.trg_TeamFull
ON dbo.TeamMembers
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;

    UPDATE t
    SET t.TeamStatus = 'Full'
    FROM dbo.Teams AS t
    INNER JOIN dbo.Hackathons AS h
        ON t.HackathonID = h.HackathonID
    WHERE t.TeamID IN (SELECT DISTINCT TeamID FROM inserted)
      AND t.TeamStatus = 'Open'
      AND (SELECT COUNT(*) FROM dbo.TeamMembers AS tm WHERE tm.TeamID = t.TeamID) >= h.MaxTeamSize;
END;
GO

-- 3b. trg_SubmissionAudit: logs INSERT and DELETE on Submissions into ActivityLog
CREATE OR ALTER TRIGGER dbo.trg_SubmissionAudit
ON dbo.Submissions
AFTER INSERT, DELETE
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO dbo.ActivityLog (TableName, ActionDone, RecordID)
    SELECT 'Submissions', 'INSERT', SubmissionID
    FROM inserted;

    INSERT INTO dbo.ActivityLog (TableName, ActionDone, RecordID)
    SELECT 'Submissions', 'DELETE', SubmissionID
    FROM deleted;
END;
GO

--------------------------------------------------------------------------------
-- 4. Sample Data (only inserted if Users table is currently empty)
--------------------------------------------------------------------------------
IF NOT EXISTS (SELECT 1 FROM dbo.Users)
BEGIN
    INSERT INTO dbo.Users (FullName, Email, PasswordHash, UserRole) VALUES
    ('Ahmed Khan',     'ahmed.khan@example.com',  'HASH001', 'Participant'),
    ('Sara Malik',     'sara.malik@example.com',  'HASH002', 'Participant'),
    ('Bilal Ahmed',    'bilal.ahmed@example.com', 'HASH003', 'Participant'),
    ('Dr. Ayesha Noor','ayesha.noor@example.com', 'HASH004', 'Judge'),
    ('Hassan Raza',    'hassan.raza@example.com', 'HASH005', 'Mentor'),
    ('Zainab Iqbal',   'zainab.iqbal@example.com','HASH006', 'Participant'),
    ('Usman Ali',      'usman.ali@example.com',   'HASH007', 'Participant');

    INSERT INTO dbo.Hackathons (Title, StartDate, EndDate, Venue, MaxTeamSize, Status) VALUES
    ('CodeFest 2026', '2026-09-12 09:00', '2026-09-13 18:00', 'SZABIST Islamabad', 4, 'Completed'),
    ('AI Hack Night', '2026-12-05 20:00', '2026-12-06 08:00', 'Online',            3, 'Ongoing');

    INSERT INTO dbo.Registrations (UserID, HackathonID) VALUES
    (1, 1), (2, 1), (3, 1), (6, 1), (7, 1), (1, 2), (2, 2);

    INSERT INTO dbo.Mentors (UserID, HackathonID) VALUES (5, 1), (5, 2);
    INSERT INTO dbo.Judges  (UserID, HackathonID) VALUES (4, 1), (4, 2);

    INSERT INTO dbo.Teams (TeamName, HackathonID, CreatedBy, TeamStatus) VALUES
    ('Byte Builders', 1, 1, 'Submitted'),
    ('Logic Lords',   1, 2, 'Open');

    INSERT INTO dbo.TeamMembers (TeamID, UserID, MemberRole) VALUES
    (1, 1, 'Captain'),
    (1, 3, 'Member'),
    (2, 2, 'Captain');

    INSERT INTO dbo.Submissions (TeamID, ProjectTitle, ProjectLink) VALUES
    (1, 'Smart Attendance App', 'github.com/ahmedk/smart-attendance'),
    (2, 'Bus Tracker System',   'github.com/saram/bus-tracker');

    INSERT INTO dbo.Evaluations (SubmissionID, JudgeID, IdeaScore, TechScore, DemoScore, Feedback) VALUES
    (1, 1, 8.00, 9.00, 7.00, 'Very clean code, demo could be smoother.'),
    (2, 1, 7.00, 7.00, 8.00, 'Good idea, needs more testing.');

    INSERT INTO dbo.Awards (HackathonID, SubmissionID, AwardTitle) VALUES
    (1, 1, '1st Place');
END;
GO
