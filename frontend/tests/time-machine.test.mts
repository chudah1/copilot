import assert from "node:assert/strict";
import test from "node:test";
import { cases, mysteryOpening, round } from "../src/lib/time-machine.ts";
import { weeklyChallenge } from "../src/lib/weekly-challenge.ts";
import { challengeInvite } from "../src/lib/time-machine-challenge.ts";
import { storyQuestion } from "../src/lib/business-stories.ts";

test("the weekly mystery rotates at Monday midnight UTC, including across years", () => {
  const first = Date.parse("2026-12-14T00:00:00Z");
  const initial = weeklyChallenge(first);
  assert.equal(initial.id, "elm");
  assert.equal(weeklyChallenge(first - 1).next, first);
  const rotation = new Set();
  let monday = first;
  for (let i = 0; i < cases.length; i++) {
    const edition = weeklyChallenge(monday);
    assert.deepEqual(weeklyChallenge(edition.next - 1), edition);
    assert.equal(edition.next - monday, 604800000);
    const opening = mysteryOpening(edition.id);
    assert.ok(opening);
    assert.equal(edition.year, Number(opening.filed.slice(0, 4)));
    const item = cases.find(c => c.id === edition.id)!;
    for (const spoiler of [item.company, item.ticker, item.final.title, item.next.title]) {
      assert.ok(!edition.clue.includes(spoiler));
    }
    rotation.add(edition.id);
    monday = edition.next;
  }
  assert.equal(rotation.size, cases.length);
  assert.equal(weeklyChallenge(monday).id, initial.id);
  assert.notEqual(weeklyChallenge(monday).edition, initial.edition);
});

test("only case IDs can open a shared mystery", () => {
  assert.equal(mysteryOpening(undefined), undefined);
  assert.equal(mysteryOpening("unknown"), undefined);
  assert.equal(mysteryOpening(cases[0].ticker), undefined);
});

test("each challenge is a fresh, anonymous replay of the same first report", () => {
  for (const item of cases) {
    const named = round(item, "opening", false);
    const sender = { ...named, note: "private note", choice: "Pass" };
    const invite = challengeInvite(sender);
    const url = new URL(invite.path, "https://penkeep.io");
    assert.equal(url.pathname, "/time-machine");
    assert.deepEqual([...url.searchParams], [["case", item.id]]);
    const opening = mysteryOpening(url.searchParams.get("case")!);
    assert.deepEqual(opening, round(item, "opening", true));
    assert.equal(invite.year, item.opening.filed.slice(0, 4));
    assert.ok(invite.text.includes(item.opening.title));
    for (const spoiler of [item.company, item.ticker, item.opening.accession, item.next.title, item.final.title, sender.note, sender.choice]) {
      assert.ok(!JSON.stringify(invite).includes(spoiler), spoiler);
    }
  }
});

test("each case spans three fiscal years and links to three dated filings", () => {
  assert.equal(cases.length, 5);
  assert.equal(new Set(cases.map(c => c.id)).size, cases.length);
  for (const item of cases) {
    const reveal = round(item, "final", true);
    assert.equal(reveal.step, "final");
    assert.equal(reveal.company, item.company);
    const periods = [item.opening, item.next, item.final];
    const start = Number(item.opening.end.slice(0, 4));
    let previous = item.priorEnd;
    for (const [index, period] of periods.entries()) {
      assert.equal(Number(period.end.slice(0, 4)), start + [0, 1, 3][index]);
      assert.ok(previous < period.end && period.end < period.filed);
      assert.equal(reveal.sources[index].filed, period.filed);
      assert.ok(reveal.sources[index].url.endsWith("/" + period.accession + "-index.htm"));
      assert.ok(period.figures.every(Number.isFinite));
      previous = period.filed;
    }
  }
});

test("neither mystery decision gets the identity, filing ID, future outcomes or follow prompt", () => {
  for (const item of cases) {
    for (const step of ["opening", "next"] as const) {
      const blind = round(item, step, true);
      assert.ok(blind.step !== "final");
      assert.equal(blind.identity, null);
      assert.equal(blind.source, null);
      const serialized = JSON.stringify(blind);
      for (const hidden of [item.company, item.ticker, item.final.title, item.final.filed, "sec.gov", "accession", "watch"]) {
        assert.ok(!serialized.includes(hidden), hidden);
      }
      if (step === "opening") assert.ok(!serialized.includes(item.next.title));
      const named = round(item, step, false);
      assert.ok(named.step !== "final");
      assert.equal(named.identity?.ticker, item.ticker);
      assert.equal(named.source?.filed, item[step].filed);
      assert.deepEqual(named.figures, blind.figures);
      assert.deepEqual(named.prior, step === "opening" ? item.prior : item.opening.figures);
    }
  }
});

test("following after a reveal uses new report figures, never the historical example", () => {
  for (const item of cases) {
    const question = storyQuestion(item, {
      ticker: item.ticker, status: "available", period: "ttm", as_of: "2026-04-12", period_end: "2026-03-31",
      metrics: [{ key: item.watch.key, label: item.watch.label, unit: "USD", value: 12345,
        sources: [{ filed_at: "2026-04-10", period_end: "2026-03-31", url: "https://www.sec.gov/Archives/example" }] }],
    });
    assert.equal(question?.value, 12345);
    assert.equal(question?.question, item.watch.question);
    assert.equal(question?.as_of, "2026-04-12");
  }
});
