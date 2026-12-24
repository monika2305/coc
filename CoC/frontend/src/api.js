export const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

const ACTOR_KEY = "glassbox.actorName";

export const getActorName = () => localStorage.getItem(ACTOR_KEY) || "";
export const setActorName = (name) => localStorage.setItem(ACTOR_KEY, name);

/**
 * fetch(), plus the name the HR user typed so audit events say who acted.
 *
 * The server records it as self-declared; it is not a login and grants nothing.
 * It is never sent from the public application pages, where the person acting is
 * the candidate.
 */
export const apiFetch = (url, options = {}) => {
  const name = getActorName().trim();
  if (!name || window.location.pathname.startsWith("/apply")) return fetch(url, options);
  const headers = new Headers(options.headers);
  // Header values are ASCII only, so names in any script are percent-encoded.
  headers.set("X-GlassBox-Actor", encodeURIComponent(name));
  return fetch(url, { ...options, headers });
};
