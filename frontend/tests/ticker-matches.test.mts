import assert from "node:assert/strict";
import test from "node:test";
import { rankMatches } from "../src/lib/ticker-matches.ts";

test("search ranks an exact ticker ahead of name and prefix matches without reordering the input", () => {
  const rows = [
    { name: "Apple Inc.", ticker: "APPL.L", exchange: "LSE" },
    { name: "AAPL", ticker: "APP", exchange: "NMS" },
    { name: "Apple Inc.", ticker: "AAPL", exchange: "NMS" },
  ];
  assert.equal(rankMatches(" aapl ", rows)[0].ticker, "AAPL");
  assert.equal(rows[0].ticker, "APPL.L");
  assert.equal(rankMatches("apple", rows)[0].ticker, "AAPL");
});

test("search handles empty data and limits long lists to six suggestions", () => {
  assert.deepEqual(rankMatches("none", []), []);
  const matches = Array.from({ length: 10 }, (_, i) => ({ name: "Example", ticker: "X" + i, exchange: "" }));
  assert.equal(rankMatches("x", matches).length, 6);
});
