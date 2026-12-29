import { api } from "./api";
import type { CompanySearchResult } from "./ticker-matches";

// This input can also contain the start of a question. Keep it out of URLs.
export function searchCompanies(query: string, signal?: AbortSignal, directoryOnly = false) {
  const body = directoryOnly ? { query, directory_only: true } : { query };
  return api.post<CompanySearchResult>("/api/research/search", body, { signal });
}
