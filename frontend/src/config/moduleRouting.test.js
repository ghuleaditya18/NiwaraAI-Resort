import test from "node:test";
import assert from "node:assert/strict";

import {
  ACTIVITIES_API_BASE_URL,
  clearSessionAuthStorage,
  DEFAULT_API_BASE_URL,
  getModuleApiBaseUrl,
  getModuleHomeRoute,
  normalizeModuleContext,
  PACKAGES_API_BASE_URL,
  VILLAS_API_BASE_URL,
} from "./moduleRouting.js";

test("all module API requests use the single Resort API URL", () => {
  for (const context of ["RESTAURANT", "SPA", "VILLA", "VILLAS", "NIWARAAI", "PACKAGE", "PACKAGES", "ACTIVITY", "ACTIVITIES", "TRANSPORT", "TRANSPORTS"]) {
    assert.equal(getModuleApiBaseUrl(context), DEFAULT_API_BASE_URL);
  }

  assert.equal(DEFAULT_API_BASE_URL, "http://127.0.0.1:8000");
  assert.equal(VILLAS_API_BASE_URL, DEFAULT_API_BASE_URL);
  assert.equal(PACKAGES_API_BASE_URL, DEFAULT_API_BASE_URL);
  assert.equal(ACTIVITIES_API_BASE_URL, DEFAULT_API_BASE_URL);
});

test("unknown or missing module context is rejected and never defaults to Restaurant", () => {
  assert.equal(normalizeModuleContext(null), null);
  assert.equal(normalizeModuleContext(""), null);
  assert.equal(normalizeModuleContext("UNKNOWN"), null);

  assert.throws(() => getModuleApiBaseUrl(null), /valid business module/i);
  assert.throws(() => getModuleApiBaseUrl("HOTEL"), /valid business module/i);
  assert.equal(getModuleHomeRoute("UNKNOWN"), "/login");
});

test("module home routes and aliases normalize consistently", () => {
  assert.equal(normalizeModuleContext("villas"), "VILLA");
  assert.equal(normalizeModuleContext("niwaraai"), "VILLA");
  assert.equal(getModuleHomeRoute("RESTAURANT"), "/");
  assert.equal(getModuleHomeRoute("SPA"), "/spa/dashboard");
  assert.equal(getModuleHomeRoute("VILLA"), "/villas/dashboard");
  assert.equal(getModuleHomeRoute("NIWARAAI"), "/villas/dashboard");
  assert.equal(getModuleHomeRoute("PACKAGE"), "/packages/dashboard");
  assert.equal(normalizeModuleContext("packages"), "PACKAGE");
  assert.equal(getModuleHomeRoute("ACTIVITY"), "/activities/dashboard");
  assert.equal(normalizeModuleContext("activities"), "ACTIVITY");
  assert.equal(getModuleHomeRoute("TRANSPORT"), "/transport/dashboard");
  assert.equal(normalizeModuleContext("transports"), "TRANSPORT");
});

test("clearSessionAuthStorage removes token, api_base_url, and auth_context on logout or module switch", () => {
  const store = new Map([
    ["access_token", "jwt-token"],
    ["api_base_url", DEFAULT_API_BASE_URL],
    ["auth_context", "VILLA"],
    ["unrelated_key", "keep"],
  ]);
  const storage = {
    removeItem(key) {
      store.delete(key);
    },
  };

  clearSessionAuthStorage(storage);

  assert.equal(store.has("access_token"), false);
  assert.equal(store.has("api_base_url"), false);
  assert.equal(store.has("auth_context"), false);
  assert.equal(store.get("unrelated_key"), "keep");
});
