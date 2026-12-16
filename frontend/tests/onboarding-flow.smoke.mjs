import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const onboardingSource = await readFile(
  new URL("../src/app/onboarding/page.tsx", import.meta.url),
  "utf8",
);

test("onboarding advances through a native form submission", () => {
  assert.match(onboardingSource, /<form[\s\S]*?onSubmit=/);
  assert.match(onboardingSource, /<Button[\s\S]*?type="submit"/);
  assert.match(onboardingSource, /<button[\s\S]*?type="button"[\s\S]*?onClick=\{handleSkip\}/);
});

test("onboarding does not gate the next question behind an exit animation", () => {
  assert.doesNotMatch(onboardingSource, /AnimatePresence/);
  assert.doesNotMatch(onboardingSource, /exit=/);
});

test("onboarding saves a complete written case from the two answers", () => {
  assert.match(onboardingSource, /\/api\/onboarding\/synthesize/);
  assert.doesNotMatch(onboardingSource, /must_remain_true:\s*null/);
  assert.doesNotMatch(onboardingSource, /turning it into monitoring checks now/i);
});

test("saving a reason opens the evidence check for the newly saved thesis", () => {
  assert.match(onboardingSource, /complete_wizard: true/);
  assert.match(onboardingSource, /new URLSearchParams\(\{ source: "onboarding", tab: "monitoring", first_check: thesis_id \}\)/);
  assert.match(onboardingSource, /router\.replace\(`\/dashboard\/positions\/\$\{encodeURIComponent\(holding\.ticker\)\}\?\$\{params\}`\)/);
  assert.doesNotMatch(onboardingSource, /ON_RECORD|handleEnterProduct/);
});
