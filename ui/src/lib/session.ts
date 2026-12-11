const STORAGE_KEY = "voice-agent-session";
const PATTERN = /^[0-9a-f]{32}$/;

function generateId(): string {
  const bytes = new Uint8Array(16);

  if (
    typeof crypto !== "undefined" &&
    typeof crypto.getRandomValues === "function"
  ) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i++) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }

  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join(
    "",
  );
}

function loadSessionId(): string {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored && PATTERN.test(stored)) {
      return stored;
    }
    const created = generateId();
    window.localStorage.setItem(STORAGE_KEY, created);
    return created;
  } catch {
    return generateId();
  }
}

export const SESSION_ID = loadSessionId();
