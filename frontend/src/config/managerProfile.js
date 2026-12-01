const LEGACY_SHARED_MANAGER_PROFILE_KEY = "resort_manager_profile";
const SHARED_MANAGER_PROFILE_PREFIX = `${LEGACY_SHARED_MANAGER_PROFILE_KEY}:`;

export function managerProfileStorageKey(user) {
  const userId = user?.id ?? user?.user_id;
  return userId === undefined || userId === null || String(userId).trim() === ""
    ? null
    : `${SHARED_MANAGER_PROFILE_PREFIX}${String(userId)}`;
}

function isManager(user) {
  return String(user?.role || "").toLowerCase() === "manager";
}

function readSharedManagerProfile(user) {
  const storageKey = managerProfileStorageKey(user);
  if (!storageKey) return null;
  try {
    const raw = localStorage.getItem(storageKey);
    if (!raw) return null;

    const profile = JSON.parse(raw);
    if (typeof profile?.full_name !== "string" || typeof profile?.phone !== "string") {
      return null;
    }
    return { full_name: profile.full_name, phone: profile.phone };
  } catch {
    return null;
  }
}

export function applySharedManagerProfile(user) {
  if (!isManager(user)) return user;
  const sharedProfile = readSharedManagerProfile(user);
  return sharedProfile ? { ...user, ...sharedProfile } : user;
}

export function saveSharedManagerProfile(user) {
  const storageKey = managerProfileStorageKey(user);
  if (!isManager(user) || !storageKey) return null;

  const profile = {
    full_name: String(user.full_name || "").trim(),
    phone: String(user.phone || "").trim(),
  };

  try {
    localStorage.removeItem(LEGACY_SHARED_MANAGER_PROFILE_KEY);
    localStorage.setItem(storageKey, JSON.stringify(profile));
  } catch {
    // The server profile remains saved if browser storage is unavailable.
  }

  return profile;
}

export function clearSharedManagerProfile(user) {
  const storageKey = managerProfileStorageKey(user);
  try {
    if (storageKey) localStorage.removeItem(storageKey);
    localStorage.removeItem(LEGACY_SHARED_MANAGER_PROFILE_KEY);
  } catch {
    // Authentication cleanup must continue if browser storage is unavailable.
  }
}

export function clearLegacySharedManagerProfile() {
  try {
    localStorage.removeItem(LEGACY_SHARED_MANAGER_PROFILE_KEY);
  } catch {
    // Authentication cleanup must continue if browser storage is unavailable.
  }
}
