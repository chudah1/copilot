import type { TokenResponse } from "@/types";
import { clearIdeaDrafts } from "./research-ideas.ts";

const ACCESS_TOKEN_KEY = "penkeep_access_token";
const REFRESH_TOKEN_KEY = "penkeep_refresh_token";

type Tokens = Pick<TokenResponse, "access_token" | "refresh_token">;
// If storage is blocked, keep a successful sign-in only until the page reloads.
let tabTokens: Tokens | null = null;

function readToken(key: string) {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function getStoredAccessToken() {
  return tabTokens?.access_token ?? readToken(ACCESS_TOKEN_KEY);
}

export function getStoredRefreshToken() {
  return tabTokens?.refresh_token ?? readToken(REFRESH_TOKEN_KEY);
}

export function storeTokens(tokens: Tokens) {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(ACCESS_TOKEN_KEY, tokens.access_token);
    window.localStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token);
    tabTokens = null;
  } catch {
    clearStoredTokens();
    tabTokens = tokens;
  }
}

export function clearResearchSession() {
  clearIdeaDrafts();
  if (typeof window === "undefined") return;
  try {
    const tab = window.sessionStorage;
    for (let i = tab.length - 1; i >= 0; i--) {
      const key = tab.key(i);
      if (key && (key.startsWith("penkeep:research:v1:") || key.startsWith("penkeep:reason:") ||
        key === "dashboard_recent_review")) tab.removeItem(key);
    }
  } catch { /* Tab storage can be disabled independently. */ }
  try {
    window.localStorage.removeItem("copilot_onboarding_wizard");
    window.localStorage.removeItem("dashboard_recent_review");
  } catch { /* No persistent storage in this browser. */ }
}

export function clearStoredTokens() {
  tabTokens = null;
  clearResearchSession();
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(ACCESS_TOKEN_KEY);
    window.localStorage.removeItem(REFRESH_TOKEN_KEY);
  } catch { /* No persistent storage in this browser. */ }
}

// Only real sign-ins change this marker. Rotating an access token must not
// discard an unfinished answer in another tab.
export const signInMarker = "penkeep:session-change";
export function beginSession(tokens: Tokens) {
  if (getStoredAccessToken()) clearResearchSession();
  storeTokens(tokens);
  try { window.localStorage.setItem(signInMarker, crypto.randomUUID()); } catch { /* tab only */ }
}

export function sessionChanged(event: StorageEvent) {
  return event.key === signInMarker || event.key === null || (event.key === ACCESS_TOKEN_KEY && !event.newValue);
}
