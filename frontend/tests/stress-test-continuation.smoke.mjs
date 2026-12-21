import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const [researchSource, authSource, connectSource, onboardingSource] = await Promise.all([
  readFile(new URL("../src/components/research/risk-check.tsx", import.meta.url), "utf8"),
  readFile(new URL("../src/lib/auth.tsx", import.meta.url), "utf8"),
  readFile(new URL("../src/app/connect/page.tsx", import.meta.url), "utf8"),
  readFile(new URL("../src/app/onboarding/page.tsx", import.meta.url), "utf8"),
]);

test("stress-test result is kept through authentication", () => {
  assert.match(researchSource, /savePendingStressTest/);
  assert.match(researchSource, /next:\s*continuationPath/);
  assert.match(authSource, /safeAuthRedirect\(redirectTo/);
});

test("authenticated continuation uses a contextual position flow", () => {
  assert.match(researchSource, /source:\s*"stress-test"/);
  assert.match(connectSource, /isStressTestFlow/);
  assert.match(connectSource, /holding_id=/);
});

test("the original draft reaches onboarding and is cleared only after completion", () => {
  assert.match(onboardingSource, /readPendingStressTest/);
  assert.match(onboardingSource, /answer1:\s*pendingStressTest\.draftThesis/);
  assert.match(onboardingSource, /source === "stress-test" \? "QUESTION_1"/);
  assert.match(onboardingSource, /clearPendingStressTest/);
});
