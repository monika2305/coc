import { useEffect, useRef, useState } from "react";
import { Check, RotateCcw, X } from "lucide-react";

const SKILLS = 8;
const PROFILES = {
  a: { skills: 7, assessment: 88, years: 5 },
  b: { skills: 6, assessment: 74, years: 4 },
  c: { skills: 5, assessment: 81, years: 3 },
  d: { skills: 6, assessment: 69, years: 2 },
};
const ELITE = "Elite institute";
const COMMUNITY = "Community college";
// Every profile appears twice, identical except for the college, and never side by side.
const DECK = [
  ["a", ELITE], ["b", COMMUNITY], ["c", COMMUNITY], ["d", ELITE],
  ["b", ELITE], ["a", COMMUNITY], ["d", COMMUNITY], ["c", ELITE],
];
const SWIPE = 90;

const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const describe = ({ skills, assessment, years }) => `${skills} of ${SKILLS} skills, ${assessment}% assessment, ${years} years`;

function verdict(split) {
  const elite = split.filter((pair) => pair.elite).length;
  if (!split.length) {
    return ["You treated every twin the same", "Same qualifications, same answer, whatever the college. That is what consistent looks like."];
  }
  const pairs = split.length === 1 ? "one pair" : `${split.length} pairs`;
  if (split.length > 1 && (elite === split.length || elite === 0)) {
    return [`You split ${pairs}, always the same way`,
      `Each time, only the ${elite ? "elite institute" : "community college"} applicant got through. That is a pattern worth a second look.`];
  }
  return [`You split ${pairs}`,
    split.length === 1
      ? `Only the ${elite ? "elite institute" : "community college"} applicant got through, with nothing else to tell them apart.`
      : "They went in both directions, so the college does not explain it. Something else did."];
}

function Mark({ selected }) {
  const Icon = selected ? Check : X;
  return (
    <span className={`inline-flex items-center gap-2 ${selected ? "text-[#7BD7A0]" : "text-[#FF7A6B]"}`}>
      <Icon className="w-5 h-5 shrink-0" aria-hidden="true" /> {selected ? "Selected" : "Rejected"}
    </span>
  );
}

function Result({ choices, onReset }) {
  const heading = useRef(null);
  useEffect(() => { heading.current.focus({ preventScroll: true }); }, []);

  const pairs = Object.entries(PROFILES).map(([key, profile]) => {
    const chose = (college) => choices[DECK.findIndex(([k, c]) => k === key && c === college)];
    return { key, profile, elite: chose(ELITE), community: chose(COMMUNITY) };
  });
  const [title, text] = verdict(pairs.filter((pair) => pair.elite !== pair.community));

  return (
    <div>
      <h3 ref={heading} tabIndex={-1} className="text-3xl sm:text-4xl font-bold tracking-tight text-balance outline-none">{title}</h3>
      <p className="mt-4 text-lg text-[#CDD2D0] leading-relaxed max-w-[56ch]">
        Every applicant had a twin with identical qualifications and a different college. {text}
      </p>
      <table className="mt-8 w-full text-left text-lg">
        <thead>
          <tr className="text-base text-[#B9BFBC]">
            <th scope="col" className="hidden sm:table-cell pb-3 font-normal">The twins</th>
            <th scope="col" className="pb-3 px-3 font-normal">{COMMUNITY}</th>
            <th scope="col" className="pb-3 px-3 font-normal">{ELITE}</th>
          </tr>
        </thead>
        <tbody>
          {pairs.map(({ key, profile, elite, community }) => (
            <tr key={key} className={`border-t border-white/15 ${elite !== community ? "bg-[#8A2A1F]/40" : ""}`}>
              <th scope="row" className="hidden sm:table-cell py-4 pl-3 font-normal text-base">{describe(profile)}</th>
              <td className="py-4 px-3"><Mark selected={community} /></td>
              <td className="py-4 px-3"><Mark selected={elite} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-6 text-base text-[#B9BFBC] leading-relaxed max-w-[62ch]">
        Eight clicks prove nothing about you. The Override Auditor checks a recruiter&rsquo;s real decisions,
        and only flags a gap that chance would rarely explain.
      </p>
      <button onClick={onReset} className="link mt-6 inline-flex items-center gap-2 text-base">
        <RotateCcw className="w-4 h-4" aria-hidden="true" /> Decide again
      </button>
    </div>
  );
}

export default function YouDecide() {
  const [choices, setChoices] = useState([]);
  const card = useRef(null);
  const drag = useRef(null);
  const leaving = useRef(false);

  const done = choices.length === DECK.length;
  const [key, college] = DECK[Math.min(choices.length, DECK.length - 1)];
  const profile = PROFILES[key];

  const place = (dx) => {
    card.current.style.transform = dx ? `translateX(${dx}px) rotate(${dx / 30}deg)` : "";
    card.current.dataset.lean = dx > SWIPE ? "select" : dx < -SWIPE ? "reject" : "";
  };

  const choose = async (selected) => {
    if (leaving.current) return;
    leaving.current = true;
    if (!still()) {
      const side = selected ? 1 : -1;
      const out = card.current.animate(
        { transform: `translateX(${side * 130}%) rotate(${side * 12}deg)`, opacity: 0 },
        { duration: 220, easing: "ease-in" },
      );
      // A hidden tab may never finish an animation, so do not wait on it for long.
      await Promise.race([out.finished, new Promise((resolve) => setTimeout(resolve, 400))]).catch(() => {});
    }
    leaving.current = false;
    if (card.current) place(0);
    setChoices((list) => [...list, selected]);
  };

  const onDown = (e) => {
    if (leaving.current || (e.pointerType === "mouse" && e.button !== 0)) return;
    drag.current = e.clientX;
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e) => { if (drag.current !== null) place(e.clientX - drag.current); };
  const onUp = (e) => {
    if (drag.current === null) return;
    const dx = e.clientX - drag.current;
    drag.current = null;
    if (Math.abs(dx) > SWIPE) choose(dx > 0);
    else place(0);
  };
  const onCancel = () => { drag.current = null; place(0); };

  return (
    <section id="you-decide" className="scroll-mt-16 py-14 sm:py-20 px-6 overflow-hidden">
      <div className="max-w-6xl mx-auto grid lg:grid-cols-[1fr_1.4fr] gap-x-16 gap-y-12">
        <div>
          <h2 className="heading">Your turn. You decide.</h2>
          <p className="mt-6 text-lg text-[#B9BFBC] leading-relaxed max-w-[40ch]">
            Eight people want the same backend job. Select or reject each one, as quickly as you like. Then GlassBox looks at you.
          </p>
        </div>

        {done ? <Result choices={choices} onReset={() => setChoices([])} /> : (
          <div className="max-w-md w-full mx-auto lg:mx-0">
            <div ref={card} className="decide-card" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onCancel}>
              <div aria-live="polite">
                <p className="text-base text-[#4A514E]">Applicant {choices.length + 1} of {DECK.length}</p>
                <p className="mt-6 text-3xl font-bold tracking-tight">{college}</p>
                <dl className="mt-6">
                  {[["Skills shown", `${profile.skills} of ${SKILLS}`], ["Assessment", `${profile.assessment}%`], ["Experience", `${profile.years} years`]].map(([label, value]) => (
                    <div key={label} className="flex justify-between py-3 border-t border-black/15 text-lg">
                      <dt className="text-[#4A514E]">{label}</dt><dd className="font-semibold tabular-nums">{value}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            </div>
            <div className="mt-6 grid grid-cols-2 gap-4">
              <button onClick={() => choose(false)} className="decide-btn hover:bg-[#FF4533] hover:border-[#FF4533] hover:text-black">Reject</button>
              <button onClick={() => choose(true)} className="decide-btn hover:bg-[#7BD7A0] hover:border-[#7BD7A0] hover:text-black">Select</button>
            </div>
            <p className="mt-4 text-base text-[#B9BFBC]">Or drag the card left to reject, right to select.</p>
          </div>
        )}
      </div>
    </section>
  );
}
