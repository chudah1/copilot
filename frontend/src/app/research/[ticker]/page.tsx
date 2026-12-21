"use client";

import { useParams } from "next/navigation";
import { CompanyFundamentals } from "@/components/research/company-fundamentals";

export default function ResearchPage() {
  const { ticker } = useParams<{ ticker: string }>();
  const symbol = ticker.toUpperCase();
  return <CompanyFundamentals key={symbol} ticker={symbol} />;
}
