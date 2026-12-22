import assert from "node:assert/strict";
import test from "node:test";
import { clearStoredTokens, getStoredAccessToken, getStoredRefreshToken, storeTokens } from "../src/lib/auth-tokens.ts";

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
