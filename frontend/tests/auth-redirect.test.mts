import assert from "node:assert/strict";
import test from "node:test";

import { safeAuthRedirect } from "../src/lib/auth-redirect.ts";

test("keeps an internal stress-test continuation URL", () => {
  assert.equal(
    safeAuthRedirect("/research/NVDA?resume=1", "/dashboard"),
    "/research/NVDA?resume=1",
  );
});

test("keeps the precise monitoring event after sign-in", () => {
  const path = "/dashboard/positions/NOW_US_EQ?tab=monitoring&event=abc";
  assert.equal(safeAuthRedirect(path, "/dashboard"), path);
});

test("falls back for absolute and protocol-relative URLs", () => {
  assert.equal(safeAuthRedirect("/dashboard/..//example.com/path", "/dashboard"), "/dashboard");
  assert.equal(safeAuthRedirect("https://example.com", "/dashboard"), "/dashboard");
  assert.equal(safeAuthRedirect("//example.com/path", "/dashboard"), "/dashboard");
  assert.equal(safeAuthRedirect("/\\example.com/path", "/dashboard"), "/dashboard");
});

test("falls back when no continuation was provided", () => {
  assert.equal(safeAuthRedirect(null, "/connect"), "/connect");
});
