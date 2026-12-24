import { useEffect, useRef } from "react";
import { ArrowRight, Lock } from "lucide-react";
import { PARTS, glassBoxScore } from "./sampleDecision";
import "./landing.css";

const PRINCIPLES = ["AI interprets.", "Rules decide.", "Humans remain accountable."];

/**
 * The hero pins while the visitor scrolls, and an opaque decision clears.
 *
 * Scroll progress (0 to 1) is written to the --p custom property, so the page
 * never re-renders while scrolling; landing.css does the rest. With reduced
 * motion the panel is simply shown clear and nothing is pinned.
 */
export default function HeroReveal({ onNavigate }) {
  const track = useRef(null);

  useEffect(() => {
    const el = track.current;
    let frame = 0;
    const update = () => {
      frame = 0;
      const distance = el.offsetHeight - window.innerHeight;
      const p = distance > 0 ? -el.getBoundingClientRect().top / distance : 1;
      el.style.setProperty("--p", Math.min(1, Math.max(0, p)).toFixed(3));
    };
    const schedule = () => { frame = frame || requestAnimationFrame(update); };
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, []);

  return (
    <section ref={track} className="reveal-track">
      <div className="reveal-stage px-6">
        <div className="max-w-6xl w-full mx-auto grid lg:grid-cols-[1.05fr_1fr] gap-8 lg:gap-16 items-center">
          <div>
            <h1 className="text-4xl sm:text-5xl xl:text-6xl font-extrabold tracking-tight leading-[1.08] text-balance">
              Hiring AI shouldn&rsquo;t be a black box.
            </h1>
            <p className="mt-5 text-base sm:text-lg text-[#CBD5E1] max-w-xl leading-relaxed">
              GlassBox shows the evidence behind every score, tests it for bias, and records who made the call.
            </p>
            <div className="mt-7 flex flex-wrap gap-3">
              <button
                onClick={() => onNavigate("/hr")}
                className="px-6 py-3.5 rounded-xl font-semibold bg-[#315FCE] hover:bg-[#2563EB] transition flex items-center gap-2"
              >
                Open the live demo <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </button>
              <a href="#decision-xray" className="px-6 py-3.5 rounded-xl font-medium border border-white/20 hover:bg-white/10 transition">
                Try the X-Ray
              </a>
            </div>
          </div>

          <div>
            <div className="reveal-box">
              <div className="reveal-content p-5 sm:p-7">
                <div className="flex items-end justify-between gap-4">
                  <div>
                    <p className="font-semibold text-lg">Candidate #18</p>
                    <p className="text-sm text-[#94A3B8]">Name and college hidden</p>
                  </div>
                  <p className="text-4xl font-bold tabular-nums">{glassBoxScore().toFixed(1)}</p>
                </div>
                <ul className="mt-5 space-y-4">
                  {PARTS.map((part) => (
                    <li key={part.label}>
                      <div className="flex justify-between gap-3 text-sm">
                        <span>{part.label} <span className="text-[#94A3B8]">{part.detail}</span></span>
                        <span className="tabular-nums shrink-0">{(part.value * part.weight * 100).toFixed(1)} / {part.weight * 100}</span>
                      </div>
                      <div className="mt-1.5 h-1.5 rounded-full bg-white/10" aria-hidden="true">
                        <div className="h-full rounded-full bg-[#38BDF8]" style={{ width: `${part.value * 100}%` }} />
                      </div>
                    </li>
                  ))}
                </ul>
                <p className="mt-5 pt-4 border-t border-white/10 text-sm text-[#CBD5E1]">Not found: Kubernetes. A recruiter decides what happens next.</p>
              </div>
              <div className="reveal-frost" aria-hidden="true">
                <Lock className="w-7 h-7" />
                <p className="mt-3 text-2xl font-bold">Rejected</p>
                <p className="mt-1 text-sm text-[#CBD5E1]">No reason given</p>
              </div>
            </div>
            <p className="mt-6 flex flex-wrap gap-x-2 text-lg sm:text-xl font-semibold">
              {PRINCIPLES.map((text, i) => (
                <span key={text} className="reveal-principle" style={{ "--i": i }}>{text}</span>
              ))}
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
