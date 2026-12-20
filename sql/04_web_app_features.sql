/*
================================================================================
  Hackathon Management System - Web App Extensions (Reactions & Comments)
  Adds HackathonReactions (Like/Dislike) and HackathonComments tables,
  plus ensures the default Admin account exists.
================================================================================
*/

USE [HackathonManagement];
GO

-- 1. HackathonReactions (Like / Dislike per user per hackathon)
IF OBJECT_ID('dbo.HackathonReactions', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.HackathonReactions (
        ReactionID   INT IDENTITY(1,1) PRIMARY KEY,
        HackathonID  INT NOT NULL,
        UserID       INT NOT NULL,
        ReactionType VARCHAR(10) NOT NULL CHECK (ReactionType IN ('Like', 'Dislike')),
        CreatedOn    DATETIME NOT NULL CONSTRAINT DF_HackReactions_Date DEFAULT (GETDATE()),
        CONSTRAINT FK_HackReactions_Hackathon FOREIGN KEY (HackathonID) REFERENCES dbo.Hackathons(HackathonID) ON DELETE CASCADE,
        CONSTRAINT FK_HackReactions_User      FOREIGN KEY (UserID)      REFERENCES dbo.Users(UserID)      ON DELETE CASCADE,
        CONSTRAINT UQ_HackReactions_Hack_User UNIQUE (HackathonID, UserID)
    );
END;
GO

-- 2. HackathonComments (User comments/reviews on a hackathon)
IF OBJECT_ID('dbo.HackathonComments', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.HackathonComments (
        CommentID   INT IDENTITY(1,1) PRIMARY KEY,
        HackathonID INT NOT NULL,
        UserID      INT NOT NULL,
        CommentText VARCHAR(1000) NOT NULL,
        CreatedOn   DATETIME NOT NULL CONSTRAINT DF_HackComments_Date DEFAULT (GETDATE()),
        CONSTRAINT FK_HackComments_Hackathon FOREIGN KEY (HackathonID) REFERENCES dbo.Hackathons(HackathonID) ON DELETE CASCADE,
        CONSTRAINT FK_HackComments_User      FOREIGN KEY (UserID)      REFERENCES dbo.Users(UserID)      ON DELETE CASCADE
    );
END;
GO

-- 3. Ensure default Admin account exists
IF NOT EXISTS (SELECT 1 FROM dbo.Users WHERE Email = 'admin123@gmail.com')
BEGIN
    INSERT INTO dbo.Users (FullName, Email, PasswordHash, UserRole)
    VALUES ('System Admin', 'admin123@gmail.com', 'admin123', 'Admin');
END;
GO
