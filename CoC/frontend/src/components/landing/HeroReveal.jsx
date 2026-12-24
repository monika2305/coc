import { useEffect, useRef, useState } from "react";
import { startFrostedGlass } from "./frostedGlass";

const prefersStill = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * A verdict behind frosted glass. Scrolling clears the glass and the same eight
 * letters turn out to be the product name.
 *
 * Scroll progress goes to the shader and to --p on the page root, which also
 * fades the header in; nothing re-renders while scrolling. Without WebGL2, or
 * with reduced motion, the name is plain text and nothing is pinned.
 */
export default function HeroReveal({ onNavigate }) {
  const track = useRef(null);
  const canvas = useRef(null);
  const [mode, setMode] = useState(() => (prefersStill() ? "still" : "glass"));

  useEffect(() => {
    const el = track.current;
    const page = el.closest(".landing");
    if (mode === "still") {
      page.style.setProperty("--p", "1");
      return undefined;
    }
    const glass = startFrostedGlass(canvas.current);
    if (!glass) {
      setMode("still");
      return undefined;
    }
    let frame = 0;
    const update = () => {
      frame = 0;
      const distance = el.offsetHeight - window.innerHeight;
      const p = Math.min(1, Math.max(0, -el.getBoundingClientRect().top / distance));
      page.style.setProperty("--p", p.toFixed(3));
      glass.setProgress(p);
    };
    const schedule = () => { frame = frame || requestAnimationFrame(update); };
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      glass.destroy();
    };
  }, [mode]);

  return (
    <section ref={track} className={`hero hero-${mode}`}>
      <div className="hero-stage">
        {mode === "glass" && <canvas ref={canvas} className="hero-canvas" aria-hidden="true" />}
        <h1 className={mode === "glass" ? "sr-only" : "hero-name"}>GlassBox</h1>
        {mode === "glass" && <p className="hero-hint" aria-hidden="true">Scroll for the reason</p>}
        <div className="hero-after">
          <p className="text-xl sm:text-2xl leading-snug max-w-[34ch] text-balance">
            Rejected and Selected are two letters apart. GlassBox shows what happened in between.
          </p>
          <div className="flex flex-wrap items-center gap-x-7 gap-y-3 shrink-0">
            <button onClick={() => onNavigate("/hr")} className="btn">Open the live demo</button>
            <a href="#decision-xray" className="link">Test it yourself</a>
          </div>
        </div>
      </div>
    </section>
  );
}
