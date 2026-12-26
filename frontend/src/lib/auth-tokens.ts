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

export function clearStoredTokens() {
  tabTokens = null;
  clearIdeaDrafts();
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(ACCESS_TOKEN_KEY);
    window.localStorage.removeItem(REFRESH_TOKEN_KEY);
  } catch { /* No persistent storage in this browser. */ }
}
