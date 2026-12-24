import HeroReveal from "./landing/HeroReveal";
import WhyRejected from "./landing/WhyRejected";
import XRayToy from "./landing/XRayToy";
import WeightSlider from "./landing/WeightSlider";
import YouDecide from "./landing/YouDecide";
import CheatTheLog from "./landing/CheatTheLog";
import Steps from "./landing/Steps";
import BeforeAfter from "./landing/BeforeAfter";
import useSectionColour from "./landing/useSectionColour";
import "./landing/landing.css";

// Dark enough for white text, and each one means something in the story.
const BLACK = "#080909";
const RED = "#43100a"; // rejected, or caught
const BLUE = "#0c2f52"; // an X-ray
const GREEN = "#0d3b2c"; // glass, and rules you can see through
const PURPLE = "#35164f"; // undecided, between the red and the blue

const SAMPLE_JOB = "/apply/GH-2026-001";

export default function LandingPage({ onNavigate }) {
  const page = useSectionColour();

  return (
    <div ref={page} className="landing">
      <header className="landing-header px-6">
        <div className="max-w-6xl mx-auto h-16 flex items-center justify-between gap-6">
          <button onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })} className="text-lg font-bold">GlassBox</button>
          <nav className="hidden md:flex items-center gap-8 text-base text-[#A3A8A6]">
            <a href="#decision-xray" className="hover:text-white">X-Ray</a>
            <a href="#weights" className="hover:text-white">Scoring</a>
            <a href="#you-decide" className="hover:text-white">You decide</a>
            <a href="#cheat-the-log" className="hover:text-white">Audit log</a>
            <a href="#how-it-works" className="hover:text-white">How it works</a>
          </nav>
          <button onClick={() => onNavigate("/hr")} className="link text-base">HR workspace</button>
        </div>
      </header>

      <main>
        <div data-colour={BLACK}><HeroReveal onNavigate={onNavigate} /></div>
        <div data-colour={RED}><WhyRejected /></div>
        <div data-colour={BLUE}><XRayToy /></div>
        <div data-colour={GREEN}><WeightSlider /></div>
        <div data-colour={PURPLE}><YouDecide /></div>
        <div data-colour={RED}><CheatTheLog /></div>
        <div data-colour={GREEN}><Steps /></div>
        <div data-colour={BLACK}><BeforeAfter /></div>

        <section data-colour={BLACK} aria-label="Try GlassBox" className="border-t border-white/15 grid md:grid-cols-2">
          <button onClick={() => onNavigate("/hr")} className="side">
            <span className="side-title">I&rsquo;m hiring</span>
            <span className="side-text">Rank 20 sample candidates without seeing a single name.</span>
          </button>
          <button onClick={() => onNavigate(SAMPLE_JOB)} className="side border-t md:border-t-0 md:border-l border-white/15">
            <span className="side-title">I&rsquo;m applying</span>
            <span className="side-text">Apply for a sample backend role and see exactly how you scored.</span>
          </button>
        </section>
      </main>

      <footer className="border-t border-white/15 px-6 py-8 text-sm text-[#A3A8A6]">
        <p className="max-w-6xl mx-auto">GlassBox is a prototype by team ArchiTechs. Every candidate shown here is invented.</p>
      </footer>
    </div>
  );
}
