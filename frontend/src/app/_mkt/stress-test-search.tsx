"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { TickerSearch } from "@/components/portfolio/ticker-search";
import { mk } from "./tokens";
import { startResearch } from "@/lib/research-timing";

export function StressTestSearch() {
  const router = useRouter();
  const [query, setQuery] = useState("");

  return (
    <div
      style={{
        marginTop: 22,
        padding: 18,
        border: `1px solid ${mk.rule}`,
        background: "rgba(255,255,255,0.5)",
        position: "relative",
        zIndex: 20,
      }}
    >
      <p
        style={{
          margin: 0,
          fontFamily: mk.mono,
          fontSize: 10,
          letterSpacing: "0.15em",
          textTransform: "uppercase",
          color: mk.accent,
        }}
      >
        Free company research
      </p>
      <p
        style={{
          margin: "8px 0 13px",
          fontFamily: mk.sans,
          fontSize: 14,
          lineHeight: 1.5,
          color: mk.inkSoft,
        }}
      >
        Search a company to understand its financial results and explore what could go wrong.
      </p>
      <TickerSearch
        value={query}
        onChange={value => { startResearch(); setQuery(value); }}
        onSelect={(ticker) => router.push(`/research/${encodeURIComponent(ticker)}`)}
        placeholder="Search NVDA, Tesla or Rolls-Royce"
      />
    </div>
  );
}
