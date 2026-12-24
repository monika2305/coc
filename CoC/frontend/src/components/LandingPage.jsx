import { useState } from "react";
import { Eye, ArrowRight } from "lucide-react";

import HeroReveal from "./landing/HeroReveal";
import XRayToy from "./landing/XRayToy";
import WeightSlider from "./landing/WeightSlider";
import OverrideReplay from "./landing/OverrideReplay";
import BeforeAfter from "./landing/BeforeAfter";

export default function LandingPage({ onNavigate }) {
  const [activeCap, setActiveCap] = useState(0);

  const capabilities = [
    {
      title: "JD Intelligence",
      subtitle: "Understand requirements & subskills",
      desc: "Extracts granular technical skills, subskills, and competencies directly from unstructured role descriptions.",
      tag: "Gemini 3.6 Flash"
    },
    {
      title: "Resume Intelligence",
      subtitle: "Extract verified project evidence",
      desc: "Parses PDF resumes, masks identity details, and links each claim to the text that supports it.",
      tag: "Identity Masked"
    },
    {
      title: "Semantic Matching",
      subtitle: "Match meaning, not just keywords",
      desc: "Uses SentenceTransformers dense vectors to classify requirements into MATCHED, PARTIAL, or MISSING.",
      tag: "MiniLM Embeddings"
    },
    {
      title: "Scenario Generation",
      subtitle: "Role-specific engineering dilemmas",
      desc: "Creates candidate-tailored technical scenario questions with objective evaluation rubrics.",
      tag: "Adaptive Rubrics"
    },
    {
      title: "Answer Evaluation",
      subtitle: "Objective rubric assessment",
      desc: "Evaluates candidate technical responses, outputting structured evidence scores, strengths, and edge-case gaps.",
      tag: "Structured Scoring"
    },
    {
      title: "Skill Intelligence",
      subtitle: "Recruiter competency synthesis",
      desc: "Synthesizes extracted qualifications into clear skill depth pills (Advanced, Proficient, Foundational).",
      tag: "Recruiter Synthesis"
    }
  ];

  return (
    <div className="min-h-screen bg-[#0B0F17] text-white font-sans antialiased selection:bg-[#315FCE] selection:text-white">
      {/* ========================================================================= */}
      {/* 🧭 TOP NAVIGATION (DARK LUXURY ENTERPRISE)                                  */}
      {/* ========================================================================= */}
      <header className="sticky top-0 z-50 bg-[#0B0F17]/90 backdrop-blur-xl border-b border-white/10">
        <div className="max-w-7xl mx-auto px-6 h-20 flex items-center justify-between">
          <div className="flex items-center gap-3.5 cursor-pointer" onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}>
            <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-[#315FCE] to-[#1E3A8A] border border-[#60A5FA]/30 flex items-center justify-center shadow-lg shadow-[#315FCE]/20">
              <Eye className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-bold text-xl tracking-tight text-white">GlassBox</span>
                <span className="hidden sm:inline text-[10px] font-mono px-2 py-0.5 rounded bg-white/10 text-[#38BDF8] border border-white/10 uppercase tracking-widest font-semibold">
                  AUDITABLE
                </span>
              </div>
              <p className="text-xs text-[#94A3B8] font-mono hidden sm:block">THE AUDITABLE HIRING DECISION LAYER</p>
            </div>
          </div>

          <nav className="hidden md:flex items-center gap-8 text-sm font-medium text-[#94A3B8]">
            <a href="#decision-xray" className="hover:text-white transition">Try the X-Ray</a>
            <a href="#weights" className="hover:text-white transition">Scoring</a>
            <a href="#override-auditor" className="hover:text-white transition">Override Auditor</a>
            <a href="#why-glassbox" className="hover:text-white transition">Why GlassBox</a>
            <a href="#ai-engine" className="hover:text-white transition">AI Engine</a>
            <a href="#how-it-works" className="hover:text-white transition">How It Works</a>
          </nav>

          <div className="flex items-center gap-3">
            <button
              onClick={() => onNavigate("/hr")}
              className="px-5 py-2.5 rounded-xl text-sm font-semibold bg-[#315FCE] hover:bg-[#2563EB] text-white transition shadow-lg shadow-[#315FCE]/25 flex items-center gap-2 border border-[#60A5FA]/30"
            >
              <span className="whitespace-nowrap"><span className="hidden sm:inline">Enter </span>HR Workspace</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      <HeroReveal onNavigate={onNavigate} />
      <XRayToy />
      <WeightSlider />
      <OverrideReplay />
      <BeforeAfter onNavigate={onNavigate} />

      {/* ========================================================================= */}
      {/* 🧠 AI CAPABILITIES                                            */}
      {/* ========================================================================= */}
      <section id="ai-engine" className="py-24 px-6 bg-[#0E131F] border-y border-white/10">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-3xl mx-auto mb-16">
            <span className="text-xs font-mono font-bold uppercase tracking-widest text-[#38BDF8]">
              Language Understanding
            </span>
            <h2 className="text-3xl sm:text-4xl font-extrabold text-white mt-3 mb-4">
              AI where language understanding matters.
            </h2>
            <p className="text-sm sm:text-base text-[#94A3B8] leading-relaxed">
              Google Gemini handles unstructured language understanding; it never sets a score, a ranking or a hiring decision.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {capabilities.map((cap, i) => (
              <div
                key={i}
                onMouseEnter={() => setActiveCap(i)}
                className={`p-6 rounded-2xl bg-[#161B26] border transition cursor-pointer flex flex-col justify-between ${
                  activeCap === i ? "border-[#38BDF8] bg-[#1A2234]" : "border-white/10 hover:border-white/20"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-sm font-bold text-white">{cap.title}</span>
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-white/10 text-[#38BDF8] border border-white/10">
                      {cap.tag}
                    </span>
                  </div>
                  <span className="text-xs font-semibold text-[#38BDF8] block mb-2">{cap.subtitle}</span>
                  <p className="text-xs text-[#94A3B8] leading-relaxed">{cap.desc}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ========================================================================= */}
      {/* 🔄 HOW IT WORKS (CLEAN HORIZONTAL PIPELINE)                    */}
      {/* ========================================================================= */}
      <section id="how-it-works" className="py-24 px-6 bg-[#0B0F17]">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-3xl mx-auto mb-16">
            <span className="text-xs font-mono font-bold uppercase tracking-widest text-[#38BDF8]">
              Technical Pipeline
            </span>
            <h2 className="text-3xl sm:text-4xl font-extrabold text-white mt-3 mb-4">
              A clean separation of understanding &amp; decision.
            </h2>
            <p className="text-sm sm:text-base text-[#94A3B8] leading-relaxed">
              The end-to-end GlassBox data flow from raw inputs to audited decisions.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 font-mono text-xs">
            {/* Step 1 */}
            <div className="p-4 rounded-2xl bg-[#161B26] border border-white/10 flex flex-col justify-between">
              <span className="text-[10px] text-[#38BDF8] font-bold block mb-2">PHASE 01</span>
              <div>
                <h4 className="text-sm font-bold text-white mb-1">JD Parsing</h4>
                <p className="text-[11px] text-[#94A3B8]">Job Description &rarr; Gemini &rarr; Structured Requirements &amp; Subskills</p>
              </div>
            </div>

            {/* Step 2 */}
            <div className="p-4 rounded-2xl bg-[#161B26] border border-white/10 flex flex-col justify-between">
              <span className="text-[10px] text-[#38BDF8] font-bold block mb-2">PHASE 02</span>
              <div>
                <h4 className="text-sm font-bold text-white mb-1">Resume Evidence</h4>
                <p className="text-[11px] text-[#94A3B8]">PDF &rarr; PII Isolation Vault &rarr; Gemini &rarr; Structured Evidence</p>
              </div>
            </div>

            {/* Step 3 */}
            <div className="p-4 rounded-2xl bg-[#161B26] border border-[#315FCE]/50 flex flex-col justify-between bg-[#315FCE]/10">
              <span className="text-[10px] text-[#38BDF8] font-bold block mb-2">PHASE 03</span>
              <div>
                <h4 className="text-sm font-bold text-white mb-1">Scoring Engine</h4>
                <p className="text-[11px] text-[#94A3B8]">Dense Vector Matching &rarr; Locked 50/30/20 Deterministic Formula</p>
              </div>
            </div>

            {/* Step 4 */}
            <div className="p-4 rounded-2xl bg-[#161B26] border border-white/10 flex flex-col justify-between">
              <span className="text-[10px] text-[#38BDF8] font-bold block mb-2">PHASE 04</span>
              <div>
                <h4 className="text-sm font-bold text-white mb-1">Fairness Audit</h4>
                <p className="text-[11px] text-[#94A3B8]">Decision X-Ray &rarr; Identity Reveal &rarr; Human Recruiter Decision</p>
              </div>
            </div>

            {/* Step 5 */}
            <div className="p-4 rounded-2xl bg-[#161B26] border border-white/10 flex flex-col justify-between">
              <span className="text-[10px] text-[#38BDF8] font-bold block mb-2">PHASE 05</span>
              <div>
                <h4 className="text-sm font-bold text-white mb-1">Governance</h4>
                <p className="text-[11px] text-[#94A3B8]">Override Audit &rarr; Recruiter Feedback, with comments about protected traits quarantined</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ========================================================================= */}
      {/* 🚪 FINAL CTA                                                              */}
      {/* ========================================================================= */}
      <section className="py-24 px-6 bg-[#0B0F17] border-t border-white/10">
        <div className="max-w-5xl mx-auto">
          <div className="text-center max-w-2xl mx-auto mb-14">
            <h2 className="text-3xl sm:text-4xl font-extrabold text-white mb-3">
              See the decision from both sides.
            </h2>
            <p className="text-sm sm:text-base text-[#94A3B8]">
              Explore GlassBox as a recruiter or experience the structured candidate journey.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            {/* Recruiter Card */}
            <div className="p-8 rounded-3xl bg-[#161B26] border border-white/15 shadow-xl flex flex-col justify-between hover:border-[#38BDF8] transition">
              <div>
                <span className="text-xs font-mono font-bold uppercase tracking-wider text-[#38BDF8] block mb-2.5">Recruiter Experience</span>
                <h3 className="text-xl font-bold text-white mb-2.5">HR Screening &amp; Audit Workspace</h3>
                <p className="text-sm text-[#94A3B8] leading-relaxed mb-8">
                  Create job openings, screen blind candidates, inspect factual semantic evidence, run Decision X-Ray proxy checks, and audit override bias.
                </p>
              </div>
              <button
                onClick={() => onNavigate("/hr")}
                className="w-full py-4 rounded-xl text-sm font-semibold bg-[#315FCE] hover:bg-[#2563EB] text-white transition flex items-center justify-center gap-2 shadow-lg shadow-[#315FCE]/20 border border-[#60A5FA]/30"
              >
                <span>Open HR Workspace</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>

            {/* Candidate Card */}
            <div className="p-8 rounded-3xl bg-[#161B26] border border-white/15 shadow-xl flex flex-col justify-between hover:border-[#A78BFA] transition">
              <div>
                <span className="text-xs font-mono font-bold uppercase tracking-wider text-[#A78BFA] block mb-2.5">Candidate Experience</span>
                <h3 className="text-xl font-bold text-white mb-2.5">Candidate Portal &amp; Assessment</h3>
                <p className="text-sm text-[#94A3B8] leading-relaxed mb-8">
                  Apply for the Senior Backend Engineer opening (GH-2026-001), take the role assessment, and see exactly how your result was reached.
                </p>
              </div>
              <button
                onClick={() => onNavigate("/apply/GH-2026-001")}
                className="w-full py-4 rounded-xl text-sm font-semibold bg-white/10 hover:bg-white/15 text-white transition flex items-center justify-center gap-2 border border-white/15"
              >
                <span>Open Candidate Portal (GH-2026-001)</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* ========================================================================= */}
      {/* 📄 FOOTER                                                                 */}
      {/* ========================================================================= */}
      <footer className="py-12 px-6 bg-[#080B11] border-t border-white/10 text-xs text-[#94A3B8] font-mono">
        <div className="max-w-6xl mx-auto flex flex-col sm:flex-row items-center justify-between gap-6">
          <div className="flex items-center gap-3">
            <div className="w-7 h-7 rounded-lg bg-[#315FCE] text-white flex items-center justify-center text-xs font-bold">
              GB
            </div>
            <span className="font-bold text-sm text-white font-sans">GlassBox</span>
            <span className="text-white/20 mx-1">&bull;</span>
            <span>The Auditable Hiring Decision Layer</span>
          </div>

          <div className="flex items-center gap-8 text-xs">
            <button onClick={() => onNavigate("/hr")} className="hover:text-white transition">
              HR Workspace
            </button>
            <button onClick={() => onNavigate("/apply/GH-2026-001")} className="hover:text-white transition">
              Candidate Portal
            </button>
            <a href="#how-it-works" className="hover:text-white transition">
              How It Works
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
