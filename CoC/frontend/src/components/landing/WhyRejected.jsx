import { useState } from "react";
import { WEIGHTS } from "./sampleDecision";

const FOUND = ["Python", "SQL", "Git", "REST APIs"];
const MISSING = ["Docker", "Kubernetes", "AWS", "Automated testing"];
const REQUIRED = FOUND.length + MISSING.length;
const ASSESSMENT = 0.78;
const YEARS = 3;
const YEARS_NEEDED = 4;
// GlassBox recommends the eight highest scores; a recruiter still decides.
const RECOMMENDED = 8;
const OTHERS = [94, 91, 88, 86, 83, 81, 78, 75, 72, 70, 67, 65, 61, 58, 54, 50, 46, 41, 37];
const TOTAL = OTHERS.length + 1;

const ordinal = (n) => `${n}${n % 100 > 10 && n % 100 < 14 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"}`;

const PER_SKILL = (100 * WEIGHTS.evidence) / REQUIRED;
const DATES_GAIN = 100 * WEIGHTS.experience * (1 - YEARS / YEARS_NEEDED);

function Fix({ label, gain, checked, onChange }) {
  return (
    <label className="flex items-center gap-4 py-3.5 border-t border-white/15 cursor-pointer hover:bg-white/5">
      <input type="checkbox" checked={checked} onChange={onChange} className="w-5 h-5 shrink-0" style={{ accentColor: "#8FB8AA" }} />
      <span className="flex-1 text-lg">{label}</span>
      <span className="tabular-nums text-[#A3A8A6]">+{gain.toFixed(1)}</span>
    </label>
  );
}

export default function WhyRejected() {
  const [shown, setShown] = useState([]);
  const [dates, setDates] = useState(false);

  const evidence = (FOUND.length + shown.length) * PER_SKILL;
  const assessment = 100 * WEIGHTS.assessment * ASSESSMENT;
  const experience = 100 * WEIGHTS.experience * (YEARS / YEARS_NEEDED) + (dates ? DATES_GAIN : 0);
  const score = evidence + assessment + experience;
  const rank = 1 + OTHERS.filter((other) => other > score).length;
  const recommended = rank <= RECOMMENDED;
  const toggle = (skill) =>
    setShown((list) => (list.includes(skill) ? list.filter((s) => s !== skill) : [...list, skill]));

  // Each bar keeps its identity and slides to its place in the ranking.
  const bars = [{ id: "you", score, at: rank - 1 },
    ...OTHERS.map((other, i) => ({ id: i, score: other, at: other > score ? i : i + 1 }))];

  return (
    <section id="why-rejected" className="scroll-mt-16 py-24 sm:py-32 px-6">
      <div className="max-w-6xl mx-auto grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] gap-x-16 gap-y-12">
        <div>
          <h2 className="heading">So, why?</h2>
          <p className="mt-6 text-lg text-[#A3A8A6] leading-relaxed">
            Your resume showed {FOUND.length} of the {REQUIRED} skills the job asks for. These are the gaps.
            Tick what you could truthfully have shown.
          </p>
          <fieldset className="mt-8 border-b border-white/15">
            <legend className="sr-only">What was missing from the resume</legend>
            {MISSING.map((skill) => (
              <Fix key={skill} label={`Evidence of ${skill}`} gain={PER_SKILL} checked={shown.includes(skill)} onChange={() => toggle(skill)} />
            ))}
            <Fix label="The missing year in your work dates" gain={DATES_GAIN} checked={dates} onChange={() => setDates((d) => !d)} />
          </fieldset>
        </div>

        <div className="why-result">
          <div role="status">
            <p className={`why-verdict ${recommended ? "text-[#7BD7A0]" : "text-[#FF4533]"}`}>
              {recommended ? "Recommended" : "Rejected"}
            </p>
            <p className="mt-4 text-lg leading-relaxed">
              Ranked {ordinal(rank)} of {TOTAL}, with {score.toFixed(1)} points.{" "}
              <span className="text-[#A3A8A6]">
                {recommended ? "A recruiter still makes the final call." : `The top ${RECOMMENDED} are recommended to the recruiter.`}
              </span>
            </p>
          </div>

          <div className="why-chart" style={{ "--n": TOTAL }} aria-hidden="true">
            <div className="why-cut" style={{ "--at": RECOMMENDED }} />
            {bars.map((bar) => (
              <div key={bar.id} className={`why-bar ${bar.id === "you" ? (recommended ? "bg-[#7BD7A0]" : "bg-[#FF4533]") : "bg-[#343A38]"}`}
                style={{ "--at": bar.at, height: `${bar.score}%`, zIndex: bar.id === "you" ? 1 : 0 }} />
            ))}
          </div>
          <div className="mt-3 grid text-base text-[#A3A8A6]" style={{ gridTemplateColumns: `${RECOMMENDED}fr ${TOTAL - RECOMMENDED}fr` }} aria-hidden="true">
            <span>Top {RECOMMENDED}</span><span className="pl-2">Everyone else</span>
          </div>

          <dl className="mt-8 grid grid-cols-3 gap-4 border-t border-white/15 pt-5">
            {[["Evidence", evidence, WEIGHTS.evidence], ["Assessment", assessment, WEIGHTS.assessment], ["Experience", experience, WEIGHTS.experience]].map(([label, points, weight]) => (
              <div key={label}>
                <dt className="text-base text-[#A3A8A6]">{label}</dt>
                <dd className="mt-1 text-xl font-semibold tabular-nums">{points.toFixed(1)} <span className="text-base font-normal text-[#A3A8A6]">/ {weight * 100}</span></dd>
              </div>
            ))}
          </dl>
          <p className="mt-6 text-sm text-[#A3A8A6]">The applicants are invented. The formula is the real one, and real applicants get this breakdown too.</p>
        </div>
      </div>
    </section>
  );
}
