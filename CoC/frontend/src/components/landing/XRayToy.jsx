import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { APPLICANT, COLLEGES, NAMES, biasedScore, glassBoxScore } from "./sampleDecision";

const START = { name: APPLICANT.name, college: APPLICANT.college };
const SCORERS = {
  biased: { label: "Biased screener", score: biasedScore },
  glassbox: { label: "GlassBox", score: glassBoxScore },
};

function Choice({ legend, name, options, value, onChange }) {
  return (
    <fieldset>
      <legend className="text-sm font-medium text-[#CBD5E1] mb-2">{legend}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map(([key, label]) => (
          <label key={key} className="cursor-pointer">
            <input type="radio" name={name} value={key} checked={value === key} onChange={() => onChange(key)} className="peer sr-only" />
            <span className="block px-4 py-2.5 rounded-lg text-sm border border-white/15 text-[#CBD5E1] hover:border-white/40 transition peer-checked:bg-white peer-checked:text-[#0B0F17] peer-checked:border-white peer-checked:font-semibold peer-focus-visible:ring-2 peer-focus-visible:ring-[#38BDF8] peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-[#0E131F]">
              {label}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

const same = (list) => list.map((item) => [item, item]);

export default function XRayToy() {
  const [scorer, setScorer] = useState("biased");
  const [person, setPerson] = useState(START);

  const { label, score } = SCORERS[scorer];
  const before = score(START);
  const after = score(person);
  const delta = after - before;
  const swapped = person.name !== START.name || person.college !== START.college;
  const stable = Math.abs(delta) < 0.05;

  return (
    <section id="decision-xray" className="scroll-mt-20 py-20 sm:py-24 px-6 bg-[#0E131F] border-y border-white/10">
      <div className="max-w-6xl mx-auto">
        <h2 className="text-3xl sm:text-4xl font-extrabold max-w-2xl text-balance">Change the name. Does the score move?</h2>
        <p className="mt-4 text-base text-[#94A3B8] max-w-2xl leading-relaxed">
          Decision X-Ray swaps details that should not matter and scores the same person again. Try it on both screeners.
        </p>

        <div className="mt-10 grid lg:grid-cols-2 gap-10 lg:gap-16">
          <div className="space-y-7">
            <Choice legend="Scored by" name="xray-scorer" value={scorer} onChange={setScorer}
              options={Object.entries(SCORERS).map(([key, s]) => [key, s.label])} />
            <Choice legend="Name" name="xray-name" value={person.name} options={same(NAMES)}
              onChange={(name) => setPerson((p) => ({ ...p, name }))} />
            <Choice legend="College" name="xray-college" value={person.college} options={same(COLLEGES)}
              onChange={(college) => setPerson((p) => ({ ...p, college }))} />
            <button onClick={() => setPerson(START)} disabled={!swapped}
              className="inline-flex items-center gap-2 text-sm text-[#93C5FD] hover:text-white disabled:opacity-40 disabled:hover:text-[#93C5FD]">
              <RotateCcw className="w-4 h-4" aria-hidden="true" /> Back to the original
            </button>
          </div>

          <div className="order-first lg:order-none rounded-2xl bg-[#161F30] p-5 sm:p-8 flex flex-col">
            <dl className="grid grid-cols-2 gap-6">
              <div>
                <dt className="text-sm text-[#94A3B8]">{START.name}, {START.college.toLowerCase()}</dt>
                <dd className="mt-2 text-4xl sm:text-5xl font-bold tabular-nums">{before.toFixed(1)}</dd>
              </div>
              <div>
                <dt className="text-sm text-[#94A3B8]">{person.name}, {person.college.toLowerCase()}</dt>
                <dd className="mt-2 text-4xl sm:text-5xl font-bold tabular-nums">{after.toFixed(1)}</dd>
              </div>
            </dl>
            <div role="status" className={`mt-6 rounded-xl p-5 min-h-[8.5rem] transition-colors ${
              !swapped ? "bg-white/5" : stable ? "bg-[#14532D]/60" : "bg-[#7F1D1D]/60"}`}>
              <p className="text-xl font-bold">
                {!swapped ? "Swap a name or college" : stable ? "PROXY-STABLE" : "PROXY-SENSITIVE"}
              </p>
              <p className="mt-1.5 text-sm text-[#E2E8F0] leading-relaxed">
                {!swapped && "Same skills, same answers, same experience. Only the label changes."}
                {swapped && stable && (scorer === "glassbox"
                  ? "The score did not move. The GlassBox formula never receives a name or a college."
                  : "These two biases happen to cancel out. Swap one at a time to see them.")}
                {swapped && !stable && `${label} moved the score by ${delta > 0 ? "+" : "\u2212"}${Math.abs(delta).toFixed(1)} points, with identical qualifications.`}
              </p>
            </div>
            <p className="mt-5 text-xs text-[#94A3B8]">
              The applicant and the biased screener are invented. The GlassBox score uses its real 50/30/20 formula.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
