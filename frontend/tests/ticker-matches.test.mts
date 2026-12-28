import assert from "node:assert/strict";
import test from "node:test";
import { directSymbol, instantCompany, isResearchQuestion, rankMatches, searchExamples } from "../src/lib/ticker-matches.ts";

test("questions bypass ticker suggestions but ordinary names and symbols still use lookup", () => {
  for (const term of ["How does Apple make money?", "why does Costco charge a fee", "Explain Apple's services",
    "Apple vs Meta?", "What's Apple's revenue", "How’s Apple doing", "Nvidia yesterday", "Apple revenue",
    "Latest earnings for Costco", "News about data centres", "Why is everyone suddenly interested in nuclear energy",
    "Has Microsoft reported earnings", "Tesla this week", "What was Apple’s latest annual revenue?",
    "NVDA gross margin in 2025", "AAPL revenue for FY 2025", "NVDA news last month", "AAPL last close",
    "Apple closing price", "Apple stock price"]) {
    assert.equal(isResearchQuestion(term), true, term);
  }
  for (const term of ["", "HOW", "AAPL", "BRK.B", "Walt Disney Co", "Best Buy", "The Coca-Cola Company", "DO & CO AG"]) {
    assert.equal(isResearchQuestion(term), false, term);
  }
});

test("exact names and symbols open locally without guessing incomplete or ambiguous names", () => {
  for (const row of searchExamples) {
    assert.equal(instantCompany(row.name.toUpperCase())?.ticker, row.ticker);
    assert.equal(instantCompany(row.ticker.toLowerCase())?.ticker, row.ticker);
  }
  assert.equal(instantCompany("  costco ")?.ticker, "COST");
  assert.equal(instantCompany("McDonald's")?.ticker, "MCD");
  for (const term of ["", "Alphabet", "Goog", "micros", "AAPL.L", "McDonald’s Corp"]) {
    assert.equal(instantCompany(term), undefined);
  }
});

test("direct lookup after a failed search only offers a ticker-shaped option", () => {
  for (const symbol of ["brk.b", "SHEL.L", "jpm", "F", "BRK-B"]) {
    assert.equal(directSymbol(symbol), symbol.toUpperCase());
  }
  for (const query of ["", "a company", "longname", "../x", "AMZN?period=ttm", "_"]) {
    assert.equal(directSymbol(query), null);
  }
});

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
