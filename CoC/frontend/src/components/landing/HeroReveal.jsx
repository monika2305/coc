import { useEffect, useRef, useState } from "react";
import { startFrostedGlass } from "./frostedGlass";

// In screen heights: scrolling that clears the glass, then that brings the name down in boxes.
const CLEARS = 1.3;
const FALLS = 1.4;
// How quickly the picture catches up with the scroll bar (per second), and the furthest it may lag.
const EASE = 7;
const LAG = 0.5;

const prefersStill = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * "Rejected" behind frosted glass, with no reason given. Scrolling clears the
 * glass to the product name, which then breaks into boxes and falls down the
 * page (see nameBoxes.js).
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
      page.style.setProperty("--fall", "1");
      return undefined;
    }
    const glass = startFrostedGlass(canvas.current);
    if (!glass) {
      setMode("still");
      return undefined;
    }
    // Mouse wheels scroll in jumps, so ease towards the scroll position.
    let shown = null;
    let last = 0;
    let frame = 0;
    const clamp01 = (v) => Math.min(1, Math.max(0, v));
    const update = (now) => {
      const scrolled = Math.min(CLEARS + FALLS, -el.getBoundingClientRect().top / window.innerHeight);
      const dt = Math.max(0, now - last) / 1000;
      last = now;
      shown = shown === null ? scrolled : shown + (scrolled - shown) * (1 - Math.exp(-dt * EASE));
      shown = Math.min(scrolled + LAG, Math.max(scrolled - LAG, shown));
      if (Math.abs(scrolled - shown) < 0.0005) shown = scrolled;
      const p = clamp01(shown / CLEARS);
      page.style.setProperty("--p", p.toFixed(4));
      page.style.setProperty("--fall", clamp01((shown - CLEARS) / FALLS).toFixed(4));
      glass.setProgress(p);
      frame = shown === scrolled ? 0 : requestAnimationFrame(update);
    };
    const schedule = () => {
      if (frame) return;
      last = performance.now();
      frame = requestAnimationFrame(update);
    };
    update(performance.now());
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
        {mode === "glass" && <p className="hero-hint" aria-hidden="true">Want to know why? Scroll.</p>}
        <div className="hero-after">
          <p className="text-xl sm:text-2xl leading-snug max-w-[34ch] text-balance">
            Nobody should have to guess why. GlassBox shows the reason behind every score.
          </p>
          <div className="flex flex-wrap items-center gap-x-7 gap-y-3 shrink-0">
            <button onClick={() => onNavigate("/hr")} className="btn">Open the live demo</button>
            <a href="#test-it" className="link">Test it yourself</a>
          </div>
        </div>
      </div>
    </section>
  );
}
