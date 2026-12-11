const STORAGE_KEY = 'voice-agent-session';
const PATTERN = /^[0-9a-f]{32}$/;

function generateId(): string {
  return crypto.randomUUID().replaceAll('-', '');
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