"use strict";

const $ = id => document.getElementById(id);
const ideaFirst = new URLSearchParams(location.search).get("study") === "idea";
const Pilot = createScorecard(ideaFirst);
const { key } = Pilot;
const study = ideaFirst ? "idea" : "company";
const firstResult = ideaFirst ? "Idea outline" : "Report";
const blank = () => Array(Pilot.slots).fill(null);
const number = n => String(n).padStart(2, "0");
let rows = blank();
let selected = 0;
let locked = false;
let lastSaved = null;

$(study).setAttribute("aria-current", "page");
document.title = (ideaFirst ? "Idea first" : "Company first") + " · penKeep pilot";
if (ideaFirst) {
  $("prompt").textContent = "“Pick a trend or a product you’re curious about. Use this to explore it. Tell me when you’d normally stop.”";
  $("intro").textContent = "Start on the homepage. Don’t suggest a company or share this sheet. Saving a question alone isn’t a follow.";
  $("questions").textContent = "“Who gets paid here? What might go wrong? Can you show me where a figure came from? What would Save and Follow each do?”";
  $("practice").hidden = false;
  $("scoring").textContent = "Each task shows unaided successes out of those assessed. Help and misses count in the denominator. Saving a question or trying an example doesn’t count as following the idea.";
}
for (const link of document.querySelectorAll(".studies a")) {
  link.onclick = () => !locked || confirm("These sessions may be unsaved. Leave this page without a backup?");
}

function warn(message) {
  $("warning").hidden = !message;
  $("warning").textContent = message;
}

function read(text) {
  const data = JSON.parse(text);
  if (!Pilot.validate(data)) throw Error("Invalid pilot data");
  return data.rows;
}

try {
  lastSaved = localStorage.getItem(key);
  if (lastSaved) rows = read(lastSaved);
  $("saved").textContent = lastSaved ? "Saved locally" : "On this device only";
} catch {
  locked = true;
  warn("Storage is blocked or the previous copy couldn’t be read. Changes stay in memory. Back up before closing.");
}

function save() {
  try {
    if (locked || localStorage.getItem(key) !== lastSaved) throw Error("Storage unavailable or changed");
    const text = JSON.stringify(Pilot.pack(rows));
    localStorage.setItem(key, text);
    lastSaved = text;
    $("saved").textContent = "Saved locally";
    warn("");
  } catch {
    locked = true;
    $("saved").textContent = "Not saved";
    warn("Browser storage is unavailable or changed in another tab. Back up this session before reloading.");
  }
}

function update(field, value) {
  const row = rows[selected];
  if (value === "") delete row[field];
  else row[field] = value;
  if ((field === "report" || field === "follow") && !Pilot.completed(value)) {
    delete row[field + "Seconds"];
    $(field + "Seconds").value = "";
  }
  save();
  sync();
}

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function field(parent, id, title) {
  const label = element("label", title);
  label.htmlFor = id;
  const menu = document.createElement("select");
  menu.id = id;
  menu.add(new Option("Not recorded", ""));
  for (const [value, text] of Object.entries(Pilot.choices[id])) menu.add(new Option(text, value));
  menu.onchange = () => update(id, menu.value);
  parent.append(label, menu);
}

for (const [id, title] of [["report", ideaFirst ? "First idea outline" : "First report"], ["follow", ideaFirst ? "First idea follow" : "First follow"]]) {
  const group = document.createElement("div");
  field(group, id, title);
  const stamp = document.createElement("div");
  stamp.className = "stamp";
  const time = document.createElement("input");
  time.id = id + "Seconds";
  time.type = "number";
  time.min = "0";
  time.max = "86400";
  time.placeholder = "Seconds";
  time.setAttribute("aria-label", title + " in seconds");
  time.oninput = () => {
    update(time.id, time.value && time.validity.valid ? Number(time.value) : "");
    if (!time.validity.valid) time.reportValidity();
  };
  const mark = element("button", "Mark now");
  mark.id = id + "Mark";
  mark.setAttribute("aria-label", "Mark " + title.toLowerCase() + " now");
  mark.onclick = () => {
    const row = rows[selected];
    if (!Pilot.completed(row[id])) row[id] = "solo";
    update(time.id, Math.max(0, Math.floor((Date.now() - row.started) / 1000)));
    load();
  };
  stamp.append(time, mark);
  group.append(stamp);
  $("timed").append(group);
}
if (ideaFirst) {
  for (const [id, title] of Object.entries(Pilot.debrief)) field($("debrief"), id, title);
  for (const [id, title] of Object.entries(Pilot.practice)) field($("practice"), id, title);
} else {
  field($("debrief"), "understanding", "What could they explain?");
  field($("debrief"), "reason", "Written case, if relevant");
}
field($("obstacle"), "blocker", "First obstacle");
field($("later"), "returnVisit", "Return during the first week");

function slotStatus(row) {
  if (!row) return "Empty";
  if (row.returnVisit) return row.returnVisit === "unknown" ? "No reply" : "Done";
  if (Pilot.ready(row, Date.now())) return "Due";
  return row.ended ? "Waiting" : "Active";
}

for (let i = 0; i < Pilot.slots; i++) {
  const button = element("button", number(i + 1));
  button.append(element("small", ""));
  button.onclick = () => { selected = i; load(); };
  $("slots").append(button);
}

function results() {
  const s = Pilot.summary(rows);
  $("progress").textContent = s.started + " of 10 started · " + s.due + " follow-ups due";
  const panel = $("results");
  panel.replaceChildren();
  function stat(name, value) {
    const line = element("div", "");
    line.className = "stat";
    line.append(element("span", name), element("b", String(value)));
    panel.append(line);
  }
  const ratio = (n, total) => total ? n + " / " + total : "—";
  const median = t => t.median === null ? "—" : t.median + "s";
  for (const [name, t, limit] of [[firstResult, s.reports, 30], ["Follow", s.follows, 90]]) {
    panel.append(element("h3", name));
    stat("Unaided / attempted", ratio(t.solo, t.attempts));
    if (!ideaFirst) stat("Unaided in under " + limit + "s", ratio(t.under, t.attempts));
    stat("Median time", median(t));
    if (t.untimed) stat("Unaided without a time", t.untimed);
    if (name === firstResult) {
      stat(Pilot.choices.report.coverage, s.missingCoverage);
      if (!ideaFirst) stat("Understood / assessed", ratio(s.understood, s.assessed));
    } else {
      stat("Chose not to follow", s.declinedFollow);
      stat("Followed, including with help", s.followed);
      if (!ideaFirst) stat("Saved reason / known owners", ratio(s.reasons, s.owners));
    }
  }
  if (ideaFirst) {
    panel.append(element("h3", "Without help / assessed"));
    for (const [id, label] of Object.entries({ ...Pilot.debrief, ...Pilot.practice })) {
      const task = s.tasks[id];
      stat(label, ratio(task.solo, task.assessed));
    }
  }
  panel.append(element("h3", "After seven days"));
  stat("Still in the first week", s.pending);
  stat("Unknown or awaiting reply", s.unknown);
  stat("Returned / known answers", ratio(s.returned, s.replied));
  if (ideaFirst) stat("Revisited the idea / known answers", ratio(s.revisited, s.replied));
  else stat("Another company / known answers", ratio(s.secondCompany, s.replied));
  panel.append(element("h3", "First obstacles"));
  if (!s.blockers.length) panel.append(element("p", "No obstacles recorded."));
  for (const [label, n] of s.blockers) stat(label, n);
}

function tick() {
  const row = rows[selected];
  if (!row) { $("elapsed").textContent = ""; return; }
  const seconds = Math.max(0, Math.floor(((row.ended || Date.now()) - row.started) / 1000));
  $("elapsed").textContent = seconds >= 3600 ? "Started " + new Date(row.started).toLocaleDateString()
    : number(Math.floor(seconds / 60)) + ":" + number(seconds % 60);
}

function sync() {
  const row = rows[selected];
  const due = row && Pilot.ready(row, Date.now());
  Array.from($("slots").children).forEach((button, i) => {
    const status = slotStatus(rows[i]);
    if (i === selected) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
    button.lastChild.textContent = status;
    button.classList.toggle("due", status === "Due");
  });
  $("start").hidden = !!row;
  $("finish").hidden = !row || !!row.ended;
  $("observations").disabled = !row;
  for (const id of ["report", "follow"]) {
    $(id + "Seconds").disabled = !Pilot.completed(row?.[id]);
    const recorded = row?.[id + "Seconds"] !== undefined;
    $(id + "Mark").textContent = recorded ? "Marked" : "Mark now";
    $(id + "Mark").disabled = !!row?.ended || recorded || (row && Date.now() - row.started >= 86400000)
      || (!!row?.[id] && !Pilot.completed(row[id]));
  }
  $("returnVisit").disabled = !due;
  $("due").textContent = !row ? "Follow up after seven full days."
    : due ? (ideaFirst ? "“Did you use penKeep again that week? What brought you back? Did you revisit the idea?”"
      : "“Did you use penKeep again that week? What brought you back? Did you look at another business?”")
    : "Ask after " + new Date(row.started + Pilot.week).toLocaleString() + ". No reminders before then.";
  tick();
  results();
}

function load() {
  $("session").textContent = "Session " + number(selected + 1);
  for (const id of [...Object.keys(Pilot.choices), "reportSeconds", "followSeconds"]) {
    $(id).value = rows[selected]?.[id] ?? "";
  }
  sync();
}

$("start").onclick = () => {
  if (rows[selected]) return;
  rows[selected] = { started: Date.now() };
  save();
  load();
};
$("finish").onclick = () => {
  rows[selected].ended = Date.now();
  save();
  sync();
};
$("remove").onclick = () => {
  if (!confirm("Clear session " + number(selected + 1) + " from this browser?")) return;
  rows[selected] = null;
  save();
  load();
};
$("backup").onclick = () => {
  const file = new Blob([JSON.stringify(Pilot.pack(rows))], { type: "application/json" });
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = "penkeep-pilot-" + study + "-" + Date.now() + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
$("restore").onclick = () => $("file").click();
$("file").onchange = async () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file) return;
  try {
    if (file.size > 32768) throw Error("File too large");
    const restored = read(await file.text());
    if (rows.some(Boolean) && !confirm("Replace all ten " + study + " sessions with this backup?")) return;
    rows = restored;
    save();
    load();
  } catch {
    warn("That isn’t a valid " + study + " study backup. Your sessions haven’t changed.");
  }
};
$("clear").onclick = () => {
  if (!confirm("Clear all ten " + study + " sessions in this browser? Downloaded backups won’t be removed.")) return;
  try {
    if (localStorage.getItem(key) !== lastSaved) throw Error("Changed elsewhere");
    localStorage.removeItem(key);
    lastSaved = null;
    locked = false;
    $("saved").textContent = "Browser copy cleared";
    warn("");
  } catch {
    warn("Couldn’t clear the browser copy. Check storage permissions or reload if another tab changed it.");
    return;
  }
  rows = blank();
  selected = 0;
  load();
};

load();
setInterval(tick, 1000);
setInterval(sync, 60000);
window.addEventListener("focus", sync);
