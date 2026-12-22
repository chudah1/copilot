// Shared by the offline moderator sheet and its tests. No account or visitor IDs.
const Pilot = (() => {
  const week = 7 * 24 * 60 * 60 * 1000;
  const slots = 10;
  const choices = {
    report: { solo: "Opened without help", assisted: "Opened with help", coverage: "Company not covered", stopped: "No report opened" },
    understanding: { both: "Two findings and a risk", findings: "Two findings only", risk: "A risk, fewer than two findings", neither: "Neither", assisted: "Needed help", skipped: "Couldn’t assess" },
    follow: { solo: "Saved without help", assisted: "Saved after prompting or help", failed: "Tried but couldn’t save", passed: "Chose not to follow", skipped: "Didn’t get this far" },
    reason: { saved: "Owner saved a reason", missed: "Owner didn’t save a reason", other: "Not an owner", skipped: "Not disclosed" },
    blocker: { none: "None", search: "Finding the company", coverage: "Missing data or coverage", language: "Understanding the figures", risk: "Finding a risk", follow: "Knowing what Follow does", auth: "Creating an account or signing in", save: "Saving checks or a reason", value: "No reason to come back", technical: "Technical problem", other: "Other" },
    returnVisit: { second: "Yes, researched another company", same: "Returned, no second company", no: "Didn’t come back", unknown: "No reply or not sure" },
  };
  const completed = value => value === "solo" || value === "assisted";
  const ready = (row, now) => row.started + week <= now;

  function validate(data, now = Date.now()) {
    if (data?.version !== 1 || !Array.isArray(data.rows) || data.rows.length !== slots) return false;
    return data.rows.every(row => {
      if (row === null) return true;
      if (!Number.isSafeInteger(row?.started) || row.started <= 0 || row.started > now) return false;
      for (const [key, value] of Object.entries(row)) {
        if (key === "started") continue;
        if (key === "ended") {
          if (!Number.isSafeInteger(value) || value < row.started || value > now) return false;
          continue;
        }
        if (key === "reportSeconds" || key === "followSeconds") {
          if (!Number.isSafeInteger(value) || value < 0 || value > 86400 || !completed(row[key.replace("Seconds", "")])) return false;
        } else if (!Object.hasOwn(choices, key) || typeof value !== "string" || !Object.hasOwn(choices[key], value)) {
          return false;
        }
      }
      return !row.returnVisit || ready(row, now);
    });
  }

  function summary(rows, now = Date.now()) {
    const started = rows.filter(Boolean);
    const count = predicate => started.filter(predicate).length;
    const observed = key => count(row => row[key] && row[key] !== "skipped");
    const mature = started.filter(row => ready(row, now));
    const known = mature.filter(row => row.returnVisit && row.returnVisit !== "unknown");
    const blockers = Object.entries(choices.blocker)
      .filter(([key]) => key !== "none")
      .map(([key, label]) => [label, count(row => row.blocker === key)])
      .filter(([, n]) => n).sort((a, b) => b[1] - a[1]);
    const time = (key, target) => {
      const attempted = key === "report" ? ["solo", "assisted", "stopped"] : ["solo", "assisted", "failed"];
      const attempts = started.filter(row => attempted.includes(row[key]));
      const solo = attempts.filter(row => row[key] === "solo");
      const times = solo.map(row => row[key + "Seconds"]).filter(Number.isFinite).sort((a, b) => a - b);
      const mid = Math.floor(times.length / 2);
      return {
        attempts: attempts.length, solo: solo.length, under: times.filter(t => t < target).length,
        untimed: solo.length - times.length,
        median: times.length ? (times[mid] + times[Math.floor((times.length - 1) / 2)]) / 2 : null,
      };
    };
    return {
      started: started.length, missingCoverage: count(r => r.report === "coverage"),
      reports: time("report", 30), follows: time("follow", 90),
      understood: count(r => r.understanding === "both" && r.report === "solo"),
      assessed: observed("understanding"),
      declinedFollow: count(r => r.follow === "passed"),
      followed: count(r => completed(r.follow)),
      owners: count(r => ["saved", "missed"].includes(r.reason)),
      reasons: count(r => r.reason === "saved"),
      pending: started.length - mature.length, due: mature.filter(r => !r.returnVisit).length,
      unknown: mature.length - known.length, replied: known.length,
      returned: known.filter(r => r.returnVisit !== "no").length,
      secondCompany: known.filter(r => r.returnVisit === "second").length,
      blockers,
    };
  }
  return { slots, week, choices, ready, completed, validate, summary };
})();
if (typeof module !== "undefined") module.exports = Pilot;
