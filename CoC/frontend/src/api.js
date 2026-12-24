// The sign-in cookie only travels when page and API share a hostname, and
// "localhost" and "127.0.0.1" count as different ones.
const localHost = window.location.hostname === "localhost" ? "localhost" : "127.0.0.1";
export const API_BASE = import.meta.env.VITE_API_BASE_URL || `http://${localHost}:8000`;

const ACTOR_KEY = "glassbox.actorName";

// Raised so the app can react in one place, whichever request was refused.
export const SIGNED_OUT = "glassbox:signed-out";
export const DENIED = "glassbox:denied";

/** The server's own explanation for a refusal, or the fallback. */
export const refusal = async (res, fallback) => {
  const body = await res.clone().json().catch(() => ({}));
  return typeof body.detail === "string" ? body.detail : fallback;
};

const send = async (url, options) => {
  const res = await fetch(url, { ...options, credentials: "include" });
  if (res.status === 429 && !url.includes("/auth/")) {
    window.dispatchEvent(new CustomEvent(DENIED, { detail: await refusal(res, "Too many requests. Try again in a minute.") }));
  }
  if (res.status === 401 && !url.includes("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));
  // Only for something the person did, not for a panel loading in the background.
  if (res.status === 403 && (options.method || "GET") !== "GET") {
    window.dispatchEvent(new CustomEvent(DENIED, { detail: await refusal(res, "You do not have access to that.") }));
  }
  return res;
};

/**
 * A candidate's private link. The secret follows the "#", which browsers never
 * send to a server, so it stays out of access logs and referrer headers.
 */
export const APPLICATION_PATH = "/apply/application";
export const applicationLink = (token) => `${window.location.origin}${APPLICATION_PATH}#${token}`;
export const applicationToken = () =>
  (window.location.pathname === APPLICATION_PATH ? window.location.hash.slice(1) : "");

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
  if (window.location.pathname.startsWith("/apply")) {
    const headers = new Headers(options.headers);
    if (applicationToken()) headers.set("X-Application-Token", applicationToken());
    return fetch(url, { ...options, headers, credentials: "omit" });
  }
  const name = getActorName().trim();
  if (!name) return send(url, options);
  const headers = new Headers(options.headers);
  // Header values are ASCII only, so names in any script are percent-encoded.
  headers.set("X-GlassBox-Actor", encodeURIComponent(name));
  return send(url, { ...options, headers });
};
