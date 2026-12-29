import { api } from "./api";
import type { CompanySearchResult } from "./ticker-matches";

// This input can also contain the start of a question. Keep it out of URLs.
export function searchCompanies(query: string, signal?: AbortSignal) {
  return api.post<CompanySearchResult>("/api/research/search", { query }, { signal });
}
