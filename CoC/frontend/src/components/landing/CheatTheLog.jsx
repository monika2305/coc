import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { sha256 } from "./sha256";

// The same idea as repositories/ledger.py: each entry's hash covers the one before it.
const EVENTS = [
  { time: "10:02", what: "20 candidates ranked", who: "System" },
  { time: "10:14", what: "Candidate #07", decision: "Selected", who: "Recruiter" },
  { time: "10:15", what: "Candidate #11", decision: "Rejected", who: "Recruiter" },
  { time: "10:21", what: "Candidate #15", decision: "Selected", who: "Recruiter" },
  { time: "10:30", what: "Candidate #04", decision: "Rejected", who: "Recruiter" },
];
const GENESIS = "0".repeat(64);

const hashOf = ({ time, what, decision, who, prev }) => sha256(JSON.stringify([time, what, decision, who, prev]));
const seal = (entry, prev) => ({ ...entry, prev, hash: hashOf({ ...entry, prev }) });
const SEALED = EVENTS.reduce((log, event) => [...log, seal(event, log.at(-1)?.hash ?? GENESIS)], []);
const SAVED = SEALED.at(-1).hash;

const short = (hash) => hash.slice(0, 8);

/** The first entry that fails, and why. */
function check(log) {
  for (let i = 0; i < log.length; i += 1) {
    if (log[i].prev !== (log[i - 1]?.hash ?? GENESIS)) return { at: i, why: `Entry ${i + 1} no longer follows entry ${i}.` };
    if (hashOf(log[i]) !== log[i].hash) return { at: i, why: `Entry ${i + 1} was changed after it was sealed.` };
  }
  return null;
}

export default function CheatTheLog() {
  const [log, setLog] = useState(SEALED);
  const broken = check(log);
  const caught = !broken && log.at(-1).hash !== SAVED;
  const touched = log !== SEALED;

  const flip = (at) => setLog((entries) => entries.map((entry, i) =>
    (i === at ? { ...entry, decision: entry.decision === "Selected" ? "Rejected" : "Selected" } : entry)));
  const reseal = () => setLog((entries) => entries.map((entry, i) =>
    (i === broken.at ? seal(entry, entries[i - 1]?.hash ?? GENESIS) : entry)));

  return (
    <section id="cheat-the-log" className="scroll-mt-16 py-24 sm:py-32 px-6">
      <div className="max-w-6xl mx-auto grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)] gap-x-16 gap-y-12">
        <div>
          <h2 className="heading">Now try to hide it.</h2>
          <p className="mt-6 text-lg text-[#A3A8A6] leading-relaxed max-w-[40ch]">
            This is the audit log. Change a decision after the fact, then see if you can cover your tracks.
          </p>
        </div>

        <div>
          <ol className="bg-[#121414] border border-white/15">
            {log.map((entry, i) => {
              const bad = broken?.at === i;
              const doubtful = broken && i > broken.at;
              return (
                <li key={entry.time} className={`log-row ${i ? "border-t border-white/15" : ""} ${bad ? "bg-[#7A2419]" : ""}`}>
                  <span className={`tabular-nums ${bad ? "" : "text-[#A3A8A6]"}`}>{entry.time}</span>
                  <span className={`min-w-0 transition-opacity ${doubtful ? "opacity-50" : ""}`}>
                    <span className="block text-lg">
                      {entry.what}
                      {entry.decision && <strong className="font-semibold"> {entry.decision.toLowerCase()}</strong>}
                    </span>
                    <span className={`block text-base ${bad ? "" : "text-[#A3A8A6]"}`}>
                      {entry.who}, seal <span className="font-mono text-sm">{short(entry.hash)}</span>
                    </span>
                  </span>
                  {entry.decision && (
                    <button onClick={() => flip(i)} className="link text-base text-right" aria-label={`Change ${entry.what} to ${entry.decision === "Selected" ? "rejected" : "selected"}`}>
                      Change<span className="hidden sm:inline"> to {entry.decision === "Selected" ? "rejected" : "selected"}</span>
                    </button>
                  )}
                </li>
              );
            })}
          </ol>

          <div className="mt-6 min-h-[11rem]">
            <div role="status">
              <p className={`text-2xl sm:text-3xl font-bold tracking-tight ${broken || caught ? "text-[#FF7A6B]" : ""}`}>
                {broken ? broken.why : caught ? "Every seal matches. You are still caught." : "Every seal matches."}
              </p>
              <p className="mt-2 text-lg text-[#CDD2D0] leading-relaxed max-w-[60ch]">
                {broken && "Each seal is worked out from the entry and the seal before it, so nothing after this point can be trusted."}
                {caught && <>
                  The audit report saved before you started ends in <span className="font-mono text-base">{short(SAVED)}</span>. Your
                  log ends in <span className="font-mono text-base">{short(log.at(-1).hash)}</span>. Rewriting the log cannot
                  change a copy someone already has.
                </>}
                {!broken && !caught && "Nobody has touched this log. Yet."}
              </p>
            </div>
            <div className="mt-5 flex flex-wrap items-center gap-x-7 gap-y-3">
              {broken && <button onClick={reseal} className="btn">Forge a new seal for entry {broken.at + 1}</button>}
              {touched && (
                <button onClick={() => setLog(SEALED)} className="link inline-flex items-center gap-2 text-base">
                  <RotateCcw className="w-4 h-4" aria-hidden="true" /> Put it back
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
