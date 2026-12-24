import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { WEIGHTS } from "./sampleDecision";

const LOCKED = Object.fromEntries(Object.entries(WEIGHTS).map(([key, w]) => [key, Math.round(w * 100)]));

const PARTS = [
  { key: "evidence", label: "Evidence", color: "#38BDF8" },
  { key: "assessment", label: "Assessment", color: "#A78BFA" },
  { key: "experience", label: "Experience", color: "#34D399" },
];

// Invented applicants, each strong somewhere different so the weights matter.
const APPLICANTS = [
  { id: "04", evidence: 1, assessment: 0.65, experience: 0.75 },
  { id: "07", evidence: 0.75, assessment: 0.95, experience: 0.8 },
  { id: "11", evidence: 0.625, assessment: 0.7, experience: 1 },
  { id: "15", evidence: 0.875, assessment: 0.8, experience: 0.4 },
  { id: "19", evidence: 0.5, assessment: 1, experience: 0.5 },
];

/** Set one weight and share the rest between the other two, in the ratio they have in `base`. */
function rebalance(base, key, value) {
  const [a, b] = PARTS.map((p) => p.key).filter((k) => k !== key);
  const rest = 100 - value;
  const ratio = base[a] + base[b] > 0 ? base : LOCKED;
  const nextA = Math.round((rest * ratio[a]) / (ratio[a] + ratio[b]));
  return { [key]: value, [a]: nextA, [b]: rest - nextA };
}

const rank = (weights) =>
  APPLICANTS
    .map((person) => ({ ...person, score: PARTS.reduce((sum, p) => sum + person[p.key] * weights[p.key], 0) }))
    .sort((x, y) => y.score - x.score || x.id.localeCompare(y.id));

const LOCKED_ORDER = rank(LOCKED).map((person) => person.id);

const START = { weights: LOCKED, base: LOCKED, active: null };

export default function WeightSlider() {
  // `base` is the weights before the current slider was touched. Working from it
  // means dragging to 100% and back restores the other two instead of losing them.
  const [{ weights, base, active }, setState] = useState(START);
  const order = rank(weights);
  const moved = order.filter((person, i) => person.id !== LOCKED_ORDER[i]).length;
  const changed = PARTS.some((p) => weights[p.key] !== LOCKED[p.key]);

  const move = (key, value) => {
    const from = key === active ? base : weights;
    setState({ weights: rebalance(from, key, value), base: from, active: key });
  };

  return (
    <section id="weights" className="scroll-mt-20 py-20 sm:py-24 px-6">
      <div className="max-w-6xl mx-auto grid lg:grid-cols-[1fr_1.25fr] gap-10 lg:gap-16">
        <div>
          <h2 className="text-3xl sm:text-4xl font-extrabold text-balance">Move the weights, change who comes first</h2>
          <p className="mt-4 text-base text-[#94A3B8] leading-relaxed">
            That is why GlassBox locks its formula at 50/30/20. Unlocking it is a separate step, and every change goes in the audit log.
          </p>

          <div className="mt-8 space-y-6">
            {PARTS.map((p) => (
              <label key={p.key} className="block">
                <span className="flex justify-between text-sm font-medium">
                  {p.label} <span className="tabular-nums">{weights[p.key]}%</span>
                </span>
                <input
                  type="range" min="0" max="100" value={weights[p.key]}
                  aria-valuetext={`${weights[p.key]} percent`}
                  onChange={(e) => move(p.key, Number(e.target.value))}
                  className="mt-2 w-full h-6 cursor-pointer"
                  style={{ accentColor: p.color }}
                />
              </label>
            ))}
          </div>
          <button onClick={() => setState(START)} disabled={!changed}
            className="mt-5 inline-flex items-center gap-2 text-sm text-[#93C5FD] hover:text-white disabled:opacity-40 disabled:hover:text-[#93C5FD]">
            <RotateCcw className="w-4 h-4" aria-hidden="true" /> Back to 50/30/20
          </button>
        </div>

        <div>
          {/* Rows stay put in the document and slide to their rank, so the reorder is visible. */}
          <ul className="weight-list" style={{ "--rows": order.length }}>
            {APPLICANTS.map(({ id }) => {
              const at = order.findIndex((person) => person.id === id);
              const person = order[at];
              const shift = LOCKED_ORDER.indexOf(id) - at;
              return (
                <li key={id} className="weight-row" style={{ "--at": at }}>
                  <div className="h-full rounded-xl bg-[#161F30] px-4 sm:px-5 flex items-center gap-4">
                    <span className="w-5 text-lg font-bold tabular-nums"><span className="sr-only">Rank </span>{at + 1}</span>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-semibold">
                        Candidate #{id}
                        {shift !== 0 && (
                          <span className={`ml-2 font-normal ${shift > 0 ? "text-[#4ADE80]" : "text-[#F87171]"}`}>
                            {shift > 0 ? "up" : "down"} {Math.abs(shift)}
                          </span>
                        )}
                      </p>
                      <div className="mt-2 h-2 rounded-full bg-white/10 overflow-hidden flex" aria-hidden="true">
                        {PARTS.map((p) => (
                          <div key={p.key} style={{ width: `${person[p.key] * weights[p.key]}%`, background: p.color }} />
                        ))}
                      </div>
                    </div>
                    <span className="w-12 text-right font-bold tabular-nums">{person.score.toFixed(1)}</span>
                  </div>
                </li>
              );
            })}
          </ul>
          <p role="status" className="mt-4 text-sm text-[#CBD5E1]">
            {!changed ? "The locked formula. Drag a weight to see what it protects."
              : moved ? `${moved} of ${order.length} candidates changed place. Nobody's qualifications did.`
              : "The scores moved, but the order held."}
          </p>
          <p className="mt-2 text-xs text-[#94A3B8]">The candidates are invented.</p>
        </div>
      </div>
    </section>
  );
}
