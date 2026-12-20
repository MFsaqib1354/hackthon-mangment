const toastEl = document.getElementById("toast");

function showToast(message, isError = false) {
  toastEl.textContent = message;
  toastEl.className = `toast ${isError ? "error" : "success"}`;
  setTimeout(() => toastEl.classList.add("hidden"), 5000);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Request failed");
  return data;
}

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

async function checkHealth() {
  const pill = document.getElementById("db-status");
  try {
    const info = await api("/api/health");
    pill.textContent = `Connected: ${info.database} (${info.server})`;
    pill.className = "status-pill ok";
  } catch (err) {
    pill.textContent = `SQL Error: ${err.message}`;
    pill.className = "status-pill err";
  }
}

async function loadLeaderboard() {
  const hid = document.getElementById("leaderboard-filter").value;
  const rows = await api(hid ? `/api/leaderboard?hackathon_id=${hid}` : "/api/leaderboard");
  const tbody = document.getElementById("leaderboard-body");
  tbody.innerHTML = rows.length
    ? rows.map((r, i) => `
        <tr>
          <td>#${i + 1}</td>
          <td>${r.Hackathon || "-"}</td>
          <td><strong>${r.TeamName}</strong></td>
          <td>${r.ProjectTitle}</td>
          <td><strong>${r.AvgScore}</strong></td>
        </tr>`).join("")
    : `<tr><td colspan="5">No evaluated submissions yet.</td></tr>`;
}

async function refreshAll() {
  try {
    const [hackathons, users, teamData, submissions, judges, reportData] = await Promise.all([
      api("/api/hackathons"),
      api("/api/users"),
      api("/api/teams"),
      api("/api/submissions"),
      api("/api/judges"),
      api("/api/reports"),
    ]);

    document.getElementById("kpi-hackathons").textContent = hackathons.length;
    document.getElementById("kpi-teams").textContent = teamData.teams.length;
    document.getElementById("kpi-submissions").textContent = submissions.length;
    document.getElementById("kpi-users").textContent = users.length;

    // Hackathons table & dropdowns
    document.getElementById("hackathons-body").innerHTML = hackathons.map((h) => `
      <tr>
        <td>${h.HackathonID}</td>
        <td><strong>${h.Title}</strong></td>
        <td>${h.Venue || "-"}</td>
        <td>${h.MaxTeamSize}</td>
        <td><span class="badge">${h.Status}</span></td>
      </tr>`).join("");

    const hackOpts = hackathons.map((h) => `<option value="${h.HackathonID}">${h.Title}</option>`).join("");
    document.getElementById("team-hackathon-select").innerHTML = hackOpts;
    document.getElementById("leaderboard-filter").innerHTML = `<option value="">All Hackathons</option>${hackOpts}`;

    // Users table & dropdowns
    document.getElementById("users-body").innerHTML = users.map((u) => `
      <tr><td>${u.UserID}</td><td>${u.FullName}</td><td>${u.Email}</td><td>${u.UserRole}</td></tr>`).join("");
    const userOpts = users.map((u) => `<option value="${u.UserID}">${u.FullName} (${u.UserRole})</option>`).join("");
    document.getElementById("team-captain-select").innerHTML = userOpts;
    document.getElementById("member-user-select").innerHTML = userOpts;

    // Teams & Roster
    document.getElementById("teams-body").innerHTML = teamData.teams.map((t) => `
      <tr>
        <td><strong>${t.TeamName}</strong></td>
        <td>${t.Hackathon}</td>
        <td>${t.MemberCount} / ${t.MaxTeamSize}</td>
        <td><span class="badge ${t.TeamStatus}">${t.TeamStatus}</span></td>
      </tr>`).join("");

    document.getElementById("roster-body").innerHTML = teamData.members.map((m) => `
      <tr><td>${m.TeamName}</td><td>${m.Hackathon}</td><td>${m.Member}</td><td>${m.MemberRole}</td></tr>`).join("");

    const teamOpts = teamData.teams.map((t) => `<option value="${t.TeamID}">${t.TeamName} (${t.Hackathon})</option>`).join("");
    document.getElementById("member-team-select").innerHTML = teamOpts;
    document.getElementById("sub-team-select").innerHTML = teamOpts;

    // Submissions & Judges
    document.getElementById("submissions-body").innerHTML = submissions.map((s) => `
      <tr><td>${s.SubmissionID}</td><td><strong>${s.ProjectTitle}</strong></td><td>${s.TeamName}</td><td>${s.Hackathon}</td><td>${s.ProjectLink || "-"}</td></tr>`).join("");
    document.getElementById("eval-sub-select").innerHTML = submissions.map((s) => `<option value="${s.SubmissionID}">${s.ProjectTitle} (${s.TeamName})</option>`).join("");
    document.getElementById("eval-judge-select").innerHTML = judges.map((j) => `<option value="${j.JudgeID}">${j.FullName} (${j.Hackathon})</option>`).join("");

    // Reports & Audit Log
    document.getElementById("audit-body").innerHTML = reportData.activity_log.map((l) => `
      <tr><td>${l.LogID}</td><td>${l.TableName}</td><td><span class="badge">${l.ActionDone}</span></td><td>${l.RecordID}</td><td>${l.ChangedOn}</td></tr>`).join("");

    document.getElementById("winners-body").innerHTML = reportData.winners.map((w) => `
      <tr><td>${w.Hackathon}</td><td><span class="badge">${w.AwardTitle}</span></td><td>${w.TeamName}</td><td>${w.ProjectTitle}</td><td>${w.AvgScore ?? "-"}</td></tr>`).join("");

    document.getElementById("active-body").innerHTML = reportData.active_participants.map((a) => `
      <tr><td>${a.FullName}</td><td>${a.HackathonsRegistered}</td><td>${a.TeamsJoined}</td></tr>`).join("");

    document.getElementById("monthly-body").innerHTML = reportData.monthly.map((m) => `
      <tr><td>${m.EventYear}</td><td>${m.EventMonth}</td><td>${m.TotalHackathons}</td><td>${m.TotalRegistrations}</td><td>${m.TotalTeams}</td><td>${m.TotalSubmissions}</td></tr>`).join("");

    await loadLeaderboard();
  } catch (err) {
    showToast(err.message, true);
  }
}

function bindForm(formId, getEndpoint, onSuccessMsg) {
  document.getElementById(formId).addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = Object.fromEntries(new FormData(form).entries());
    try {
      const res = await api(getEndpoint(payload), { method: "POST", body: JSON.stringify(payload) });
      showToast(res.message || onSuccessMsg);
      form.reset();
      await refreshAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

bindForm("form-hackathon", () => "/api/hackathons", "Hackathon created.");
bindForm("form-team", () => "/api/teams", "Team created.");
bindForm("form-member", (p) => `/api/teams/${p.TeamID}/members`, "Member added.");
bindForm("form-submission", () => "/api/submissions", "Submission saved.");
bindForm("form-eval", () => "/api/evaluations", "Evaluation saved.");
bindForm("form-user", () => "/api/users", "User registered.");
document.getElementById("leaderboard-filter").addEventListener("change", loadLeaderboard);

checkHealth().then(refreshAll);
