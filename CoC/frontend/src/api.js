// The sign-in cookie only travels when page and API share a hostname, and
// "localhost" and "127.0.0.1" count as different ones.
const localHost = window.location.hostname === "localhost" ? "localhost" : "127.0.0.1";
export const API_BASE = import.meta.env.VITE_API_BASE_URL || `http://${localHost}:8000`;

const ACTOR_KEY = "glassbox.actorName";

export const getActorName = () => localStorage.getItem(ACTOR_KEY) || "";
export const setActorName = (name) => localStorage.setItem(ACTOR_KEY, name);

/**
 * fetch(), plus whatever says who is acting: the sign-in cookie, or failing that
 * the name typed in the header, which the server records as self-declared.
 *
 * Neither is sent from the public application pages, where the person acting is
 * the candidate.
 */
export const apiFetch = (url, options = {}) => {
  if (window.location.pathname.startsWith("/apply")) return fetch(url, { ...options, credentials: "omit" });
  const name = getActorName().trim();
  if (!name) return fetch(url, { ...options, credentials: "include" });
  const headers = new Headers(options.headers);
  // Header values are ASCII only, so names in any script are percent-encoded.
  headers.set("X-GlassBox-Actor", encodeURIComponent(name));
  return fetch(url, { ...options, headers, credentials: "include" });
};
