import assert from "node:assert/strict";
import test from "node:test";

const base = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";

test("the public privacy policy and usage controls are discoverable without signing in", async () => {
  const response = await fetch(new URL("/privacy", base), { redirect: "error" });
  assert.equal(response.status, 200);
  const page = await response.text();
  assert.match(page, /<h1[^>]*>Privacy policy<\/h1>/);
  assert.match(page, /id="usage"/);
  assert.match(page, /href="mailto:privacy@penkeep.io"/);
  assert.doesNotMatch(page, /LEGAL ENTITY NAME|REGISTERED ADDRESS/);
  const home = await (await fetch(base)).text();
  assert.match(home, /<footer[^>]*>.*href="\/privacy"/s);
  const sitemap = await (await fetch(new URL("/sitemap.xml", base))).text();
  assert.match(sitemap, /\/privacy<\/loc>/);
});
