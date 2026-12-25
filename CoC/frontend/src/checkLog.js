import { sha256 } from "./components/landing/sha256.js";

// The same fields, in the same order, as _HASHED in repositories/ledger.py.
const HASHED = ["organization_id", "seq", "occurred_at", "event_type", "subject", "actor_kind",
  "actor_label", "detail", "timeline_id", "record_digest", "prev_hash"];
const FIRST = "0".repeat(64);

/** Recompute a saved audit log. Nothing is sent anywhere. */
export function checkLog(text, savedHash = "") {
  let file;
  try { file = JSON.parse(text); } catch { file = null; }
  const entries = file?.entries;
  if (file?.format !== "glassbox-audit-log" || !Array.isArray(entries) || entries.length === 0) {
    return { readable: false };
  }

  const problems = [];
  let previous = FIRST;
  entries.forEach((entry, i) => {
    const seq = i + 1;
    if (entry?.seq !== seq) problems.push(`Entry ${seq} is missing or out of order.`);
    else if (entry.prev_hash !== previous) problems.push(`Entry ${seq} does not follow the entry before it.`);
    if (sha256(JSON.stringify(HASHED.map((k) => entry?.[k] ?? null))) !== entry?.entry_hash) {
      problems.push(`Entry ${seq} was changed after it was sealed.`);
    }
    previous = entry?.entry_hash;
  });

  const wanted = savedHash.trim().toLowerCase();
  const found = wanted ? entries.find((e) => e?.entry_hash === wanted) : null;
  if (wanted && !found) problems.push("The hash you saved is not in this log. It was rebuilt or cut short.");
  return {
    readable: true, intact: problems.length === 0, problems, count: entries.length,
    anchored: Boolean(found), last: entries.at(-1)?.entry_hash,
    from: entries[0]?.occurred_at, to: entries.at(-1)?.occurred_at,
  };
}
