const env = typeof import.meta !== "undefined" && import.meta.env ? import.meta.env : {};

export const DEFAULT_API_BASE_URL = env.VITE_API_BASE_URL || "http://127.0.0.1:8000";
// Compatibility aliases intentionally resolve to the single Resort API.
// Module specific VITE URLs are no longer read.
export const VILLAS_API_BASE_URL = DEFAULT_API_BASE_URL;
export const PACKAGES_API_BASE_URL = DEFAULT_API_BASE_URL;
export const ACTIVITIES_API_BASE_URL = DEFAULT_API_BASE_URL;

const CONTEXT_ALIASES = Object.freeze({
  RESTAURANT: "RESTAURANT",
  SPA: "SPA",
  VILLA: "VILLA",
  VILLAS: "VILLA",
  NIWARAAI: "VILLA",
  PACKAGE: "PACKAGE",
  PACKAGES: "PACKAGE",
  ACTIVITY: "ACTIVITY",
  ACTIVITIES: "ACTIVITY",
  TRANSPORT: "TRANSPORT",
  TRANSPORTS: "TRANSPORT",
});

export function normalizeModuleContext(context) {
  const key = String(context || "").trim().toUpperCase();
  return CONTEXT_ALIASES[key] || null;
}

export function getModuleApiBaseUrl(
  context,
  {
    mainBaseUrl = DEFAULT_API_BASE_URL,
  } = {},
) {
  const normalized = normalizeModuleContext(context);
  if (normalized) return mainBaseUrl;
  throw new Error("Please select a valid business module before signing in.");
}

export function getModuleHomeRoute(context) {
  const normalized = normalizeModuleContext(context);
  if (normalized === "SPA") return "/spa/dashboard";
  if (normalized === "VILLA") return "/villas/dashboard";
  if (normalized === "PACKAGE") return "/packages/dashboard";
  if (normalized === "ACTIVITY") return "/activities/dashboard";
  if (normalized === "TRANSPORT") return "/transport/dashboard";
  if (normalized === "RESTAURANT") return "/";
  return "/login";
}

export function clearSessionAuthStorage(storage) {
  if (!storage) return;
  storage.removeItem("access_token");
  storage.removeItem("api_base_url");
  storage.removeItem("auth_context");
}
