import assert from "node:assert/strict";
import test from "node:test";
import { directSymbol, selectedTicker, isResearchQuestion, rankMatches, searchMode } from "../src/lib/ticker-matches.ts";

test("questions bypass ticker suggestions but ordinary names and symbols still use lookup", () => {
  for (const term of ["How does Apple make money?", "why does Costco charge a fee", "Explain Apple's services",
    "Apple vs Meta?", "Apple vs Meta", "Will Apple", "What's Apple's revenue", "How’s Apple doing", "Nvidia yesterday", "Apple revenue",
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

test("adding a question to a company name or share class changes the search route", () => {
  for (const [company, mode, question] of [
    ["TASER International", "directory", "How much did TASER International bring in last year"],
    ["Mueller Industries", "directory", "Tell me how Mueller Industries makes money"],
    ["Watsco Inc", "directory", "Watsco Inc sales growth"],
    ["WSO.B", "listings", "WSO.B vs. WSO"],
  ]) {
    assert.equal(searchMode(company), mode, company);
    assert.equal(searchMode(question), "question", question);
    assert.equal(searchMode(question, true), "invalid", question);
  }
});

test("uncertain wording stays in the directory until the user chooses a route", () => {
  for (const input of ["NVDA FCF", "Eaton Corporation plc", "DO & CO AG", "Sales mix by region", " a\tb "]) {
    assert.equal(searchMode(input), "directory", input);
    assert.equal(searchMode(input, true), "listings", input);
  }
  for (const input of ["Visa", "BRK.B", " 0700.HK "]) assert.equal(searchMode(input), "listings", input);
  assert.equal(searchMode("  "), "empty");
  assert.equal(searchMode("Will Apple"), "question");
  assert.equal(searchMode("Will Apple", true), "invalid");
  const phrase = "x ".repeat(250) + "y";
  assert.equal(searchMode(phrase.slice(0, 99)), "directory");
  assert.equal(searchMode(phrase.slice(0, 101)), "ask-only");
  assert.equal(searchMode(phrase.slice(0, 101), true), "invalid");
  assert.equal(searchMode(phrase), "invalid");
});

test("enter respects a manual choice, otherwise only an exact listing in the results", () => {
  const matches = ["SAMPLE-A", "SAMPLE-B"].map(ticker => ({ ticker, name: "Sample", exchange: "" }));
  assert.equal(selectedTicker({ matches, exact_ticker: null }), undefined);
  assert.equal(selectedTicker({ matches: matches.slice(0, 1), exact_ticker: null }), undefined);
  assert.equal(selectedTicker({ matches, exact_ticker: "OTHER" }), undefined);
  assert.equal(selectedTicker({ matches, exact_ticker: "SAMPLE-B" }), "SAMPLE-B");
  assert.equal(selectedTicker({ matches, exact_ticker: "SAMPLE-A" }, 1), "SAMPLE-B");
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
