import HeroReveal from "./landing/HeroReveal";
import WhyRejected from "./landing/WhyRejected";
import YouDecide from "./landing/YouDecide";
import TestIt from "./landing/TestIt";
import BoxField from "./landing/BoxField";
import useSectionColour from "./landing/useSectionColour";
import "./landing/landing.css";

// Dark enough for white text, and each one means something in the story.
const BLACK = "#080909";
const RED = "#43100a"; // rejected
const PURPLE = "#35164f"; // undecided, between the red and the blue after it

const SAMPLE_JOB = "/apply/GH-2026-001";

export default function LandingPage({ onNavigate }) {
  const page = useSectionColour();

  return (
    <div ref={page} className="landing">
      <BoxField />
      <header className="landing-header px-6">
        <div className="max-w-6xl mx-auto h-16 flex items-center justify-between gap-6">
          <button onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })} className="text-lg font-bold">GlassBox</button>
          <nav className="hidden md:flex items-center gap-8 text-base text-[#A3A8A6]">
            <a href="#why-rejected" className="hover:text-white">So, why?</a>
            <a href="#you-decide" className="hover:text-white">You decide</a>
            <a href="#test-it" className="hover:text-white">Test it</a>
          </nav>
          <button onClick={() => onNavigate("/hr")} className="link text-base">HR workspace</button>
        </div>
      </header>

      <main>
        <div data-colour={BLACK}><HeroReveal onNavigate={onNavigate} /></div>
        <div data-colour={RED}><WhyRejected /></div>
        <div data-colour={PURPLE}><YouDecide /></div>
        <TestIt />

        <section data-colour={BLACK} aria-label="Try GlassBox">
          <div className="px-6 pt-14 sm:pt-20 pb-12">
            <div className="max-w-6xl mx-auto">
              <h2 className="heading max-w-[18ch]">AI interprets. Rules decide. Humans remain accountable.</h2>
              <p className="mt-6 max-w-[52ch] text-lg leading-relaxed text-[#CDD2D0]">
                Gemini reads resumes for evidence. It never sets a score, a ranking or a hiring decision.
              </p>
            </div>
          </div>
          <div className="border-t border-white/15 grid md:grid-cols-2">
            <button onClick={() => onNavigate("/hr")} className="side">
              <span className="side-title">I&rsquo;m hiring</span>
              <span className="side-text">Rank 20 sample candidates without seeing a single name.</span>
            </button>
            <button onClick={() => onNavigate(SAMPLE_JOB)} className="side border-t md:border-t-0 md:border-l border-white/15">
              <span className="side-title">I&rsquo;m applying</span>
              <span className="side-text">Apply for a sample backend role and see exactly how you scored.</span>
            </button>
          </div>
        </section>
      </main>

      <footer className="border-t border-white/15 px-6 py-8 text-sm text-[#A3A8A6]">
        <p className="max-w-6xl mx-auto">GlassBox is a prototype by team ArchiTechs. Every candidate shown here is invented.</p>
      </footer>
    </div>
  );
}
