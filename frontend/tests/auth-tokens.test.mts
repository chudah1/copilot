import assert from "node:assert/strict";
import test from "node:test";
import { clearStoredTokens, getStoredAccessToken, getStoredRefreshToken, sessionChanged, signInMarker, storeTokens } from "../src/lib/auth-tokens.ts";

test("sign-out removes private handoffs but token renewals do not disrupt another tab", () => {
  const keys = new Set(["penkeep:research:v1:V", "penkeep:reason:holding", "dashboard_recent_review", "unrelated"]);
  Object.defineProperty(globalThis, "window", { configurable: true, value: {
    sessionStorage: { get length() { return keys.size; }, key: (index: number) => [...keys][index],
      removeItem: (key: string) => keys.delete(key) },
  } });
  clearStoredTokens();
  assert.deepEqual([...keys], ["unrelated"]);
  assert.equal(sessionChanged({ key: "penkeep_access_token", newValue: "renewed" } as StorageEvent), false);
  assert.equal(sessionChanged({ key: "penkeep_access_token", newValue: null } as StorageEvent), true);
  assert.equal(sessionChanged({ key: signInMarker } as StorageEvent), true);
});

test("blocked storage does not break public pages or leave a session after sign-out", () => {
  Object.defineProperty(globalThis, "window", { configurable: true, value: {
    get localStorage() { throw new Error("Storage blocked"); },
  } });
  assert.equal(getStoredAccessToken(), null);
  assert.equal(getStoredRefreshToken(), null);
  storeTokens({ access_token: "access", refresh_token: "refresh" });
  assert.equal(getStoredAccessToken(), "access");
  assert.equal(getStoredRefreshToken(), "refresh");
  clearStoredTokens();
  assert.equal(getStoredAccessToken(), null);
  assert.equal(getStoredRefreshToken(), null);
});

test("a partially written session cannot mix new and old tokens", () => {
  const storage = new Map<string, string>();
  let writes = 0;
  Object.defineProperty(globalThis, "window", { configurable: true, value: {
    localStorage: {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem(key: string, value: string) {
        if (++writes === 4) throw new Error("No space left");
        storage.set(key, value);
      },
      removeItem: (key: string) => storage.delete(key),
    },
  } });
  storeTokens({ access_token: "first", refresh_token: "old" });
  assert.equal(storage.size, 2);
  storeTokens({ access_token: "second", refresh_token: "new" });
  assert.equal(storage.size, 0);
  assert.equal(getStoredAccessToken(), "second");
  assert.equal(getStoredRefreshToken(), "new");
  clearStoredTokens();
  assert.equal(getStoredAccessToken(), null);
});
