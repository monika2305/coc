import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, X } from 'lucide-react';

const SEEN = "glassbox_tour_closed";

/** Each step is ticked off by doing it, not by pressing Next. */
const STEPS = [
  { id: "decide", action: "Open Decide first", title: "Judge one applicant before you see the score",
    text: "Press Start, read the evidence and make your own call." },
  { id: "reveal", action: "Open the top applicant", title: "See why someone ranked first",
    text: "You get the lines behind the score, but no name. Press Reveal Identity to see it: the log records that you looked." },
  { id: "override", action: "Reject the top applicant", title: "Go against GlassBox",
    text: "You are allowed to, but you have to write down why." },
  { id: "log", action: "Open Accountability", title: "Now find what you did",
    text: "Your decision is in the audit log. Changing it later would break the seal." },
];

const closedBefore = () => { try { return localStorage.getItem(SEEN) === "1"; } catch { return false; } };

export default function GuidedTour({ done, onGo, onRestart }) {
  const [open, setOpen] = useState(() => !closedBefore());
  const [started, setStarted] = useState(false);
  const heading = useRef(null);
  const at = STEPS.findIndex((step) => !done.has(step.id));
  const step = STEPS[at];

  useEffect(() => { if (started) heading.current?.focus({ preventScroll: true }); }, [at, started]);

  const close = () => {
    try { localStorage.setItem(SEEN, "1"); } catch { /* it will just show again */ }
    setOpen(false);
  };
  const begin = () => { onRestart(); setStarted(true); setOpen(true); };

  const link = "text-sm text-mute hover:text-ink underline underline-offset-4";
  const solid = "shrink-0 inline-flex items-center gap-2 px-5 py-2.5 text-sm font-semibold bg-solid hover:bg-solid-hover text-on-solid transition";

  if (!open) {
    return <div className="px-4 sm:px-8 pb-6 max-w-[1520px] w-full mx-auto"><button onClick={begin} className={link}>Take the guided tour</button></div>;
  }

  return (
    <aside aria-label="Guided tour" className="sticky bottom-0 z-30 border-t border-line-strong bg-panel">
      <div className="max-w-[1520px] mx-auto px-4 sm:px-8 py-4 flex flex-wrap items-center gap-x-8 gap-y-3">
        {started && (
          <ol className="flex gap-1.5" aria-label={`${done.size} of ${STEPS.length} steps done`}>
            {STEPS.map((s, i) => (
              <li key={s.id} className={`w-7 h-7 grid place-items-center text-xs font-semibold border tabular-nums ${
                done.has(s.id) ? "bg-good-tint border-good-line text-good" : i === at ? "border-ink text-ink" : "border-line text-mute"
              }`}>
                {done.has(s.id) ? <Check className="w-4 h-4" aria-label={`${s.title}: done`} /> : i + 1}
              </li>
            ))}
          </ol>
        )}
        <div className="flex-1 min-w-[15rem]" aria-live="polite">
          <p ref={heading} tabIndex={-1} className="font-semibold text-ink outline-none">
            {!started ? "New here? Try the whole idea in four steps" : step ? step.title : "Done. Now try to hide what you did"}
          </p>
          <p className={`text-sm text-soft mt-0.5 ${started ? "" : "hidden sm:block"}`}>
            {!started ? "You judge someone, check the score, overrule it, then find your own decision in the log."
              : step ? step.text
              : "Your decision is in the list as Recruiter Decision. If anyone changes it later, the check above stops saying Intact."}
          </p>
        </div>
        {!started ? <button onClick={begin} className={solid}>Start the tour <ArrowRight className="w-4 h-4" aria-hidden="true" /></button>
          : step ? <button onClick={() => onGo(step.id)} className={solid}>{step.action} <ArrowRight className="w-4 h-4" aria-hidden="true" /></button>
          : <button onClick={close} className={solid}>Finish</button>}
        {(!started || step) && (
          <button onClick={close} aria-label="Close the tour" className="p-1.5 text-mute hover:text-ink"><X className="w-5 h-5" aria-hidden="true" /></button>
        )}
      </div>
    </aside>
  );
}
