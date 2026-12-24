import { useEffect, useRef, useState } from "react";
import { Check, RotateCcw, X } from "lucide-react";

// Twenty invented decisions where the formula said "advance" every time.
// 1 means the recruiter rejected the person anyway.
const GROUPS = [
  { label: "State university", decisions: [0, 0, 0, 0, 1, 0, 0, 0, 0, 0] },
  { label: "Community college", decisions: [1, 0, 1, 1, 1, 0, 1, 1, 0, 1] },
];
// Two-sided Fisher's exact test on 1 of 10 against 7 of 10, the auditor's own test.
const P_VALUE = "0.020";

const TOTAL = GROUPS.reduce((sum, g) => sum + g.decisions.length, 0);
const STEP_MS = 190;

const overridden = (decisions) => decisions.reduce((sum, d) => sum + d, 0);
const prefersStill = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Plays once when scrolled into view: decisions land one by one, then the pattern is flagged. */
export default function OverrideReplay() {
  const [shown, setShown] = useState(0);
  const [playing, setPlaying] = useState(false);
  const board = useRef(null);

  useEffect(() => {
    if (prefersStill()) {
      setShown(TOTAL);
      return undefined;
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        observer.disconnect();
        setPlaying(true);
      }
    }, { threshold: 0.6 });
    observer.observe(board.current);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!playing) return undefined;
    if (shown >= TOTAL) {
      setPlaying(false);
      return undefined;
    }
    const timer = setTimeout(() => setShown((n) => n + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [playing, shown]);

  const replay = () => {
    if (prefersStill()) return;
    setShown(0);
    setPlaying(true);
  };

  const done = shown >= TOTAL;

  return (
    <section id="override-auditor" className="scroll-mt-20 py-20 sm:py-24 px-6 bg-[#0E131F] border-y border-white/10">
      <div className="max-w-6xl mx-auto">
        <h2 className="text-3xl sm:text-4xl font-extrabold max-w-2xl text-balance">One override is judgement. Seven can be a pattern.</h2>
        <p className="mt-4 text-base text-[#94A3B8] max-w-2xl leading-relaxed">
          Recruiters can always overrule the score. GlassBox watches whether they do it more often to one group.
        </p>

        <div ref={board} className="mt-10 rounded-2xl bg-[#161F30] p-5 sm:p-8">
          <p className="text-sm text-[#CBD5E1]">All 20 people were recommended to advance. The recruiter decides:</p>
          <div className="mt-6 space-y-6">
            {GROUPS.map((group, row) => {
              // Decisions alternate between the groups, as they would arrive in real work.
              const visible = group.decisions.filter((_, i) => i * GROUPS.length + row < shown);
              return (
                <div key={group.label} className="grid md:grid-cols-[11rem_1fr_9rem] gap-x-6 gap-y-2.5 md:items-center">
                  <p className="font-semibold">{group.label}</p>
                  <div className="grid grid-cols-10 gap-1.5 sm:gap-2" role="img"
                    aria-label={`${overridden(group.decisions)} of ${group.decisions.length} overridden and rejected`}>
                    {group.decisions.map((rejected, i) => (
                      <span key={i} className={`aspect-square max-h-12 w-full rounded-md flex items-center justify-center transition duration-200 ${
                        i >= visible.length ? "bg-white/5 scale-90" : rejected ? "bg-[#B91C1C]" : "bg-[#1F4D3A]"}`}>
                        {i < visible.length && (rejected ? <X className="w-4 h-4" /> : <Check className="w-4 h-4 text-[#86EFAC]" />)}
                      </span>
                    ))}
                  </div>
                  <p className="text-sm text-[#CBD5E1] tabular-nums md:text-right">{overridden(visible)} overridden</p>
                </div>
              );
            })}
          </div>

          <div role="status" className={`mt-8 rounded-xl p-5 min-h-[7rem] transition-colors duration-500 ${done ? "bg-[#78350F]/70" : "bg-white/5"}`}>
            <p className="text-xl font-bold">{done ? "Flagged for review" : "Recording decisions"}</p>
            {done && (
              <p className="mt-1.5 text-sm text-[#FEF3C7] leading-relaxed max-w-3xl">
                7 of 10 overridden against 1 of 10. If the group made no difference, a gap this large would appear about 2% of the time
                (Fisher&rsquo;s exact test, <span className="whitespace-nowrap">p = {P_VALUE}</span>). That is a reason to ask, not proof of bias.
              </p>
            )}
          </div>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-[#94A3B8]">The decisions are invented. The test is the one the Override Auditor runs.</p>
            <button onClick={replay} disabled={!done}
              className="motion-reduce:hidden inline-flex items-center gap-2 text-sm text-[#93C5FD] hover:text-white disabled:opacity-40">
              <RotateCcw className="w-4 h-4" aria-hidden="true" /> Play again
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
