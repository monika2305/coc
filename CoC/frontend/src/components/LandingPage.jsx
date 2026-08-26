import React, { useState } from "react";
import {
  Shield,
  Eye,
  Activity,
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  Sparkles,
  Zap,
  Lock,
  UserCheck,
  FileText,
  BarChart3,
  Layers,
  ChevronRight,
  HelpCircle,
  ShieldCheck,
  Check,
  RefreshCw,
  Sliders,
  Scale,
  ArrowDown
} from "lucide-react";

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
      desc: "Parses PDF resumes with 100% PII isolation, mapping claims strictly to factual project implementations.",
      tag: "Zero-PII Pipeline"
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
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-white/10 text-[#38BDF8] border border-white/10 uppercase tracking-widest font-semibold">
                  AUDITABLE
                </span>
              </div>
              <p className="text-xs text-[#94A3B8] font-mono hidden sm:block">THE AUDITABLE HIRING DECISION LAYER</p>
            </div>
          </div>

          <nav className="hidden md:flex items-center gap-8 text-sm font-medium text-[#94A3B8]">
            <a href="#why-glassbox" className="hover:text-white transition">Why GlassBox</a>
            <a href="#wow-factors" className="hover:text-white transition">Auditability</a>
            <a href="#ai-engine" className="hover:text-white transition">AI Engine</a>
            <a href="#how-it-works" className="hover:text-white transition">How It Works</a>
            <a href="#scoring" className="hover:text-white transition">Scoring</a>
          </nav>

          <div className="flex items-center gap-3">
            <button
              onClick={() => onNavigate("/hr")}
              className="px-5 py-2.5 rounded-xl text-sm font-semibold bg-[#315FCE] hover:bg-[#2563EB] text-white transition shadow-lg shadow-[#315FCE]/25 flex items-center gap-2 border border-[#60A5FA]/30"
            >
              <span>Enter HR Workspace</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      {/* ========================================================================= */}
      {/* 🚀 SECTION 1 — HERO                                                       */}
      {/* ========================================================================= */}
      <section className="relative pt-20 pb-28 px-6 overflow-hidden bg-gradient-to-b from-[#0B0F17] via-[#0F172A] to-[#0B0F17]">
        {/* Glow backdrop */}
        <div className="absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[700px] h-[350px] bg-[#315FCE]/15 blur-[120px] rounded-full pointer-events-none" />

        <div className="max-w-6xl mx-auto flex flex-col items-center text-center relative z-10">
          {/* Eyebrow */}
          <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-white/5 border border-white/10 text-[#38BDF8] text-xs font-mono font-semibold uppercase tracking-widest mb-8 shadow-inner">
            <Sparkles className="w-4 h-4 text-[#38BDF8]" />
            <span>AI-ASSISTED &bull; HUMAN-ACCOUNTABLE</span>
          </div>

          {/* Headline */}
          <h1 className="text-5xl sm:text-7xl font-extrabold tracking-tight text-white leading-[1.08] mb-6">
            Hiring AI shouldn&rsquo;t be <br />
            <span className="bg-gradient-to-r from-white via-[#93C5FD] to-[#38BDF8] bg-clip-text text-transparent">
              a black box.
            </span>
          </h1>

          {/* Subheading */}
          <p className="text-xl sm:text-2xl text-[#E2E8F0] font-medium max-w-3xl leading-snug mb-4">
            Make every hiring decision explainable, challengeable, and auditable.
          </p>

          <p className="text-sm sm:text-base text-[#94A3B8] max-w-2xl leading-relaxed mb-10">
            GlassBox uses AI to understand job requirements, extract candidate evidence, and assess responses — while keeping the final score deterministic and the human decision accountable.
          </p>

          {/* CTAs */}
          <div className="flex flex-col sm:flex-row items-center gap-4 w-full sm:w-auto mb-16">
            <button
              onClick={() => onNavigate("/hr")}
              className="w-full sm:w-auto px-8 py-4 rounded-xl text-base font-semibold bg-[#315FCE] hover:bg-[#2563EB] text-white transition shadow-xl shadow-[#315FCE]/30 flex items-center justify-center gap-2.5 border border-[#60A5FA]/40"
            >
              <span>Enter HR Workspace</span>
              <ArrowRight className="w-5 h-5" />
            </button>

            <a
              href="#how-it-works"
              className="w-full sm:w-auto px-8 py-4 rounded-xl text-base font-medium bg-white/5 hover:bg-white/10 text-white border border-white/15 transition flex items-center justify-center gap-2"
            >
              <span>See How It Works</span>
              <ArrowDown className="w-4 h-4 text-[#94A3B8]" />
            </a>
          </div>

          {/* Trust Statement */}
          <div className="flex flex-wrap items-center justify-center gap-6 sm:gap-10 text-xs sm:text-sm text-[#94A3B8] font-mono border-t border-white/10 pt-8 w-full max-w-3xl mb-16">
            <span className="flex items-center gap-2 text-white/90">
              <Check className="w-4 h-4 text-[#38BDF8]" />
              AI extracts evidence
            </span>
            <span className="text-white/20">&bull;</span>
            <span className="flex items-center gap-2 text-white/90">
              <Check className="w-4 h-4 text-[#38BDF8]" />
              GlassBox scores deterministically
            </span>
            <span className="text-white/20">&bull;</span>
            <span className="flex items-center gap-2 text-white/90">
              <Check className="w-4 h-4 text-[#38BDF8]" />
              Humans remain accountable
            </span>
          </div>

          {/* ===================================================================== */}
          {/* 💎 HERO PRODUCT VISUAL: THE GLASSBOX DECISION PANEL                   */}
          {/* ===================================================================== */}
          <div className="w-full max-w-4xl text-left bg-gradient-to-b from-[#1E293B]/90 to-[#0F172A]/95 border border-white/15 rounded-3xl p-6 sm:p-8 shadow-2xl shadow-black/80 backdrop-blur-2xl relative group">
            {/* Top Bar of Card */}
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-white/10 pb-5 mb-6">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-[#315FCE]/20 border border-[#315FCE]/40 flex items-center justify-center text-[#38BDF8] font-mono font-bold text-sm">
                  #18
                </div>
                <div>
                  <div className="flex items-center gap-2.5">
                    <h3 className="text-lg font-bold text-white">Candidate #18</h3>
                    <span className="text-xs px-2.5 py-0.5 rounded-full font-mono bg-[#EAF4EC]/10 text-[#4ADE80] border border-[#4ADE80]/30 font-semibold">
                      AI RECOMMENDATION: ADVANCE
                    </span>
                  </div>
                  <p className="text-xs text-[#94A3B8]">Senior Full-Stack AI/Python Engineer &bull; Blind Screening Active</p>
                </div>
              </div>

              <div className="flex items-center gap-3 font-mono">
                <div className="text-right">
                  <span className="text-[10px] text-[#94A3B8] block uppercase">Final Match</span>
                  <span className="text-2xl font-black text-[#38BDF8]">87%</span>
                </div>
              </div>
            </div>

            {/* Middle Score Components Bar */}
            <div className="grid grid-cols-3 gap-3 mb-6 font-mono text-center">
              <div className="p-3 rounded-xl bg-white/5 border border-white/10">
                <span className="text-[11px] text-[#94A3B8] block">Skills Match (50%)</span>
                <span className="text-lg font-bold text-white">92%</span>
              </div>
              <div className="p-3 rounded-xl bg-white/5 border border-white/10">
                <span className="text-[11px] text-[#94A3B8] block">Assessment (30%)</span>
                <span className="text-lg font-bold text-[#A78BFA]">84%</span>
              </div>
              <div className="p-3 rounded-xl bg-white/5 border border-white/10">
                <span className="text-[11px] text-[#94A3B8] block">Experience (20%)</span>
                <span className="text-lg font-bold text-[#4ADE80]">90%</span>
              </div>
            </div>

            {/* Semantic Evidence Item Excerpts */}
            <div className="space-y-3 mb-6">
              <div className="text-xs font-mono font-semibold uppercase tracking-wider text-[#94A3B8]">
                Extracted Semantic Evidence Citations
              </div>

              {/* Excerpt 1 */}
              <div className="p-3.5 rounded-xl bg-white/5 border border-white/10 flex items-start justify-between gap-3 text-xs">
                <div>
                  <div className="flex items-center gap-2 mb-1">
                    <span className="font-bold text-white">FastAPI Microservices</span>
                    <span className="px-2 py-0.2 rounded text-[10px] font-bold bg-[#EAF4EC]/20 text-[#4ADE80] border border-[#4ADE80]/30 font-mono">
                      MATCHED (94%)
                    </span>
                  </div>
                  <p className="text-[#94A3B8] italic">
                    &ldquo;Architected high-throughput FastAPI backends handling 50,000 req/sec with async SQLAlchemy.&rdquo;
                  </p>
                </div>
              </div>

              {/* Excerpt 2 */}
              <div className="p-3.5 rounded-xl bg-white/5 border border-white/10 flex items-start justify-between gap-3 text-xs">
                <div>
                  <div className="flex items-center gap-2 mb-1">
                    <span className="font-bold text-white">PostgreSQL Architecture</span>
                    <span className="px-2 py-0.2 rounded text-[10px] font-bold bg-[#EAF4EC]/20 text-[#4ADE80] border border-[#4ADE80]/30 font-mono">
                      MATCHED (91%)
                    </span>
                  </div>
                  <p className="text-[#94A3B8] italic">
                    &ldquo;Designed PostgreSQL read replicas and configured connection pooling to resolve 504 gateway spikes.&rdquo;
                  </p>
                </div>
              </div>

              {/* Excerpt 3 */}
              <div className="p-3.5 rounded-xl bg-white/5 border border-white/10 flex items-start justify-between gap-3 text-xs">
                <div>
                  <div className="flex items-center gap-2 mb-1">
                    <span className="font-bold text-white">Kubernetes Cluster Admin</span>
                    <span className="px-2 py-0.2 rounded text-[10px] font-bold bg-[#F8EDE4]/20 text-[#FBBF24] border border-[#FBBF24]/30 font-mono">
                      PARTIAL (68%)
                    </span>
                  </div>
                  <p className="text-[#94A3B8] italic">
                    &ldquo;Containerization evidence found with Docker; production Kubernetes cluster administration lacks explicit citations.&rdquo;
                  </p>
                </div>
              </div>
            </div>

            {/* Bottom Actions inside Mockup */}
            <div className="pt-4 border-t border-white/10 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2">
                <button
                  onClick={() => onNavigate("/hr")}
                  className="px-4 py-2 rounded-lg bg-white/10 hover:bg-white/15 text-white font-medium transition flex items-center gap-1.5"
                >
                  <Eye className="w-3.5 h-3.5 text-[#38BDF8]" />
                  <span>Inspect Evidence</span>
                </button>
                <button
                  onClick={() => onNavigate("/hr")}
                  className="px-4 py-2 rounded-lg bg-[#315FCE]/20 hover:bg-[#315FCE]/30 text-[#38BDF8] border border-[#315FCE]/40 font-medium transition flex items-center gap-1.5"
                >
                  <Sliders className="w-3.5 h-3.5" />
                  <span>Decision X-Ray</span>
                </button>
              </div>

              <span className="text-[11px] font-mono text-[#94A3B8]">
                Guaranteed: Demographic proxies (College, Gap, ZIP) excluded from score.
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* ========================================================================= */}
      {/* 🔄 SECTION 2 — THE CORE TRANSFORMATION                                    */}
      {/* ========================================================================= */}
      <section id="why-glassbox" className="py-24 px-6 bg-[#0E131F] border-y border-white/10">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-3xl mx-auto mb-16">
            <span className="text-xs font-mono font-bold uppercase tracking-widest text-[#38BDF8]">
              The Core Transformation
            </span>
            <h2 className="text-3xl sm:text-5xl font-extrabold text-white mt-3 mb-5">
              AI can recommend. <br />
              <span className="text-[#38BDF8]">GlassBox lets you challenge the decision.</span>
            </h2>
            <p className="text-base text-[#94A3B8] leading-relaxed">
              We convert opaque, untestable AI predictions into a fully visible, auditable decision layer with mathematical proof of fairness.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-6 items-center">
            {/* Step 1: Black Box */}
            <div className="p-8 rounded-3xl bg-[#161B26] border border-white/10 text-center flex flex-col justify-between h-full shadow-lg">
              <div>
                <span className="text-xs font-mono font-bold text-[#EF4444] uppercase tracking-widest mb-4 block">01 &bull; THE BLACK BOX</span>
                <div className="w-16 h-16 rounded-2xl bg-[#EF4444]/10 border border-[#EF4444]/30 text-[#EF4444] flex items-center justify-center mx-auto mb-6">
                  <Lock className="w-8 h-8" />
                </div>
                <h3 className="text-lg font-bold text-white mb-2">Opaque AI Score</h3>
                <p className="text-xs text-[#94A3B8] leading-relaxed">
                  Traditional AI outputs a single confidence score (e.g. 87%) with no visible breakdown, making proxy bias and hallucinated assumptions impossible to detect.
                </p>
              </div>
              <div className="mt-8 p-3 rounded-xl bg-black/40 border border-white/5 font-mono text-xs text-[#EF4444]">
                Decision: Uninspectable
              </div>
            </div>

            {/* Step 2: GlassBox Transformation */}
            <div className="p-8 rounded-3xl bg-gradient-to-b from-[#1E293B] to-[#161F30] border-2 border-[#315FCE] text-center flex flex-col justify-between h-full shadow-2xl relative scale-105">
              <div className="absolute -top-3 left-1/2 -translate-x-1/2 px-3 py-1 rounded-full bg-[#315FCE] text-white font-mono text-[10px] font-bold uppercase tracking-wider shadow-md">
                GLASSBOX LAYER
              </div>
              <div>
                <span className="text-xs font-mono font-bold text-[#38BDF8] uppercase tracking-widest mb-4 block">02 &bull; TRANSPARENT DECOMPOSITION</span>
                <div className="w-16 h-16 rounded-2xl bg-[#315FCE]/20 border border-[#315FCE]/40 text-[#38BDF8] flex items-center justify-center mx-auto mb-6">
                  <Eye className="w-8 h-8" />
                </div>
                <h3 className="text-lg font-bold text-white mb-2">Five-Point Verification</h3>
                <div className="space-y-2 text-xs font-mono text-[#94A3B8] text-left mt-4">
                  <div className="p-2 rounded bg-black/30 flex justify-between"><span>1. Semantic Evidence:</span> <span className="text-white">Citations</span></div>
                  <div className="p-2 rounded bg-black/30 flex justify-between"><span>2. Locked Formula:</span> <span className="text-white">50/30/20</span></div>
                  <div className="p-2 rounded bg-black/30 flex justify-between"><span>3. Decision X-Ray:</span> <span className="text-[#4ADE80]">Proxy-Stable</span></div>
                  <div className="p-2 rounded bg-black/30 flex justify-between"><span>4. Override Audit:</span> <span className="text-[#A78BFA]">Fisher&rsquo;s Test</span></div>
                  <div className="p-2 rounded bg-black/30 flex justify-between"><span>5. Quality Learning:</span> <span className="text-[#38BDF8]">Supervised</span></div>
                </div>
              </div>
              <div className="mt-6 p-3 rounded-xl bg-[#315FCE]/20 border border-[#315FCE]/40 font-mono text-xs text-[#38BDF8] font-bold">
                Decision: Explainable &amp; Challengeable
              </div>
            </div>

            {/* Step 3: Accountable Decision */}
            <div className="p-8 rounded-3xl bg-[#161B26] border border-white/10 text-center flex flex-col justify-between h-full shadow-lg">
              <div>
                <span className="text-xs font-mono font-bold text-[#4ADE80] uppercase tracking-widest mb-4 block">03 &bull; GOVERNANCE</span>
                <div className="w-16 h-16 rounded-2xl bg-[#4ADE80]/10 border border-[#4ADE80]/30 text-[#4ADE80] flex items-center justify-center mx-auto mb-6">
                  <Scale className="w-8 h-8" />
                </div>
                <h3 className="text-lg font-bold text-white mb-2">Accountable Decision</h3>
                <p className="text-xs text-[#94A3B8] leading-relaxed">
                  Hiring leaders defend decisions backed by verifiable proof. If audited, the organization can mathematically prove proxy invariance and demonstrate recruiter equity.
                </p>
              </div>
              <div className="mt-8 p-3 rounded-xl bg-black/40 border border-white/5 font-mono text-xs text-[#4ADE80]">
                Decision: 100% Defensible
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ========================================================================= */}
      {/* 🛡️ SECTION 3 — WOW FACTORS (THREE DIFFERENTIATORS)                         */}
      {/* ========================================================================= */}
      <section id="wow-factors" className="py-28 px-6 bg-[#0B0F17]">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-3xl mx-auto mb-20">
            <span className="text-xs font-mono font-bold uppercase tracking-widest text-[#38BDF8]">
              The Three Wow Factors
            </span>
            <h2 className="text-3xl sm:text-5xl font-extrabold text-white mt-3 mb-5">
              Don&rsquo;t just trust the recommendation. <br />
              <span className="text-[#38BDF8]">Test it.</span>
            </h2>
            <p className="text-base text-[#94A3B8] leading-relaxed">
              Three verifiable architectural layers designed to challenge AI recommendations and prevent human bias.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
            {/* Block 1: Decision X-Ray */}
            <div className="p-8 rounded-3xl bg-[#131926] border border-white/10 flex flex-col justify-between shadow-xl hover:border-[#315FCE] transition group">
              <div>
                <span className="text-xs font-mono font-bold text-[#38BDF8] uppercase tracking-wider block mb-3">01 &bull; PROXY FAIRNESS</span>
                <h3 className="text-2xl font-bold text-white mb-3">Decision X-Ray</h3>
                <p className="text-sm text-[#94A3B8] leading-relaxed mb-6">
                  Change audit-only proxy attributes while holding qualifications constant and test whether the recommendation changes.
                </p>

                {/* Micro Demo Card */}
                <div className="p-4 rounded-2xl bg-black/50 border border-white/10 font-mono text-xs space-y-2 mb-6">
                  <div className="text-[#38BDF8] font-bold pb-2 border-b border-white/10">Qualifications: CONSTANT</div>
                  <div className="flex justify-between text-[#94A3B8]"><span>College:</span> <span className="text-white">Tier 1 &rarr; Tier 3</span></div>
                  <div className="flex justify-between text-[#94A3B8]"><span>Career Gap:</span> <span className="text-white">0 &rarr; 12 months</span></div>
                  <div className="pt-2 border-t border-white/10 text-[#4ADE80] font-bold flex items-center justify-between">
                    <span>Result:</span>
                    <span>✓ PROXY-STABLE</span>
                  </div>
                </div>
              </div>

              <div className="pt-4 border-t border-white/10 text-xs font-mono text-[#38BDF8] font-semibold flex items-center justify-between">
                <span>Counterfactual sensitivity test</span>
                <ChevronRight className="w-4 h-4 group-hover:translate-x-1 transition" />
              </div>
            </div>

            {/* Block 2: Override Auditor */}
            <div className="p-8 rounded-3xl bg-[#131926] border border-white/10 flex flex-col justify-between shadow-xl hover:border-[#A78BFA] transition group">
              <div>
                <span className="text-xs font-mono font-bold text-[#A78BFA] uppercase tracking-wider block mb-3">02 &bull; HUMAN AUDIT</span>
                <h3 className="text-2xl font-bold text-white mb-3">Override Auditor</h3>
                <p className="text-sm text-[#94A3B8] leading-relaxed mb-6">
                  AI isn&rsquo;t the only source of bias. GlassBox audits human overrides too when recruiter decisions diverge from recommendations.
                </p>

                {/* Micro Demo Card */}
                <div className="p-4 rounded-2xl bg-black/50 border border-white/10 font-mono text-xs space-y-2 mb-6">
                  <div className="flex justify-between text-[#94A3B8]"><span>AI Recommendation:</span> <span className="text-[#4ADE80]">ADVANCE</span></div>
                  <div className="flex justify-between text-[#94A3B8]"><span>Human Decision:</span> <span className="text-[#EF4444]">REJECT</span></div>
                  <div className="pt-2 border-t border-white/10 flex justify-between text-[#A78BFA] font-bold">
                    <span>Divergence Analysis:</span>
                    <span>Fisher&rsquo;s Exact Test</span>
                  </div>
                </div>
              </div>

              <div className="pt-4 border-t border-white/10 text-xs font-mono text-[#A78BFA] font-semibold flex items-center justify-between">
                <span>Audit the human in the loop</span>
                <ChevronRight className="w-4 h-4 group-hover:translate-x-1 transition" />
              </div>
            </div>

            {/* Block 3: Feedback Learning */}
            <div className="p-8 rounded-3xl bg-[#131926] border border-white/10 flex flex-col justify-between shadow-xl hover:border-[#34D399] transition group">
              <div>
                <span className="text-xs font-mono font-bold text-[#34D399] uppercase tracking-wider block mb-3">03 &bull; QUALITY AUDIT</span>
                <h3 className="text-2xl font-bold text-white mb-3">Feedback Learning</h3>
                <p className="text-sm text-[#94A3B8] leading-relaxed mb-6">
                  GlassBox learns from AI mistakes without blindly learning recruiter bias. Safety gate quarantines forbidden demographic proxies.
                </p>

                {/* Micro Demo Card */}
                <div className="p-4 rounded-2xl bg-black/50 border border-white/10 font-mono text-xs space-y-1.5 mb-6 text-[#94A3B8]">
                  <div className="text-[#34D399] font-bold">AI Mistake &rarr; Human Feedback</div>
                  <div>&bull; Safety Gate: <span className="text-[#34D399]">Proxy Biases Quarantined</span></div>
                  <div>&bull; Gemini Insight: <span className="text-white">Pattern Diagnosis</span></div>
                  <div className="pt-2 border-t border-white/10 text-white font-bold flex justify-between">
                    <span>Scoring Formula:</span>
                    <span className="text-[#34D399]">Untouched</span>
                  </div>
                </div>
              </div>

              <div className="pt-4 border-t border-white/10 text-xs font-mono text-[#34D399] font-semibold flex items-center justify-between">
                <span>Learn without losing control</span>
                <ChevronRight className="w-4 h-4 group-hover:translate-x-1 transition" />
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ========================================================================= */}
      {/* 🧠 SECTION 4 — AI CAPABILITIES                                            */}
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
              Google Gemini handles unstructured language understanding; GlassBox handles the decision logic.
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
      {/* 🔄 SECTION 5 — HOW IT WORKS (CLEAN HORIZONTAL PIPELINE)                    */}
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
                <p className="text-[11px] text-[#94A3B8]">Override Disparity Audit &rarr; Supervised Feedback Learning</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ========================================================================= */}
      {/* ⚖️ SECTION 6 — TRANSPARENT SCORING (THE GOVERNING PRINCIPLE)              */}
      {/* ========================================================================= */}
      <section id="scoring" className="py-24 px-6 bg-[#0E131F] border-t border-white/10 text-center">
        <div className="max-w-4xl mx-auto">
          <span className="text-xs font-mono font-bold uppercase tracking-widest text-[#38BDF8]">
            Intelligence Without Surrendering Control
          </span>
          <h2 className="text-3xl sm:text-5xl font-extrabold text-white mt-3 mb-5 leading-tight">
            &ldquo;Gemini provides the intelligence. <br />
            <span className="text-[#38BDF8]">GlassBox provides the accountability.</span>&rdquo;
          </h2>
          <p className="text-base text-[#94A3B8] max-w-2xl mx-auto leading-relaxed mb-12">
            Large language models handle unstructured linguistic evidence. The final hiring score remains strictly deterministic, and the LLM never decides rankings or hire/reject verdicts.
          </p>

          {/* Large Formula Display */}
          <div className="bg-[#161B26] border border-white/15 rounded-3xl p-8 max-w-3xl mx-auto shadow-2xl">
            <span className="text-xs uppercase font-mono tracking-widest text-[#94A3B8] block mb-6 font-semibold">
              Locked Deterministic Scoring Formula
            </span>
            <div className="grid grid-cols-1 sm:grid-cols-4 gap-4 font-mono">
              <div className="p-5 rounded-2xl bg-black/40 border border-white/10">
                <span className="text-3xl font-extrabold text-[#38BDF8] block">50%</span>
                <span className="text-xs text-[#94A3B8] mt-1.5 block">Skills Match</span>
              </div>
              <div className="p-5 rounded-2xl bg-black/40 border border-white/10">
                <span className="text-3xl font-extrabold text-[#A78BFA] block">30%</span>
                <span className="text-xs text-[#94A3B8] mt-1.5 block">Role Assessment</span>
              </div>
              <div className="p-5 rounded-2xl bg-black/40 border border-white/10">
                <span className="text-3xl font-extrabold text-[#34D399] block">20%</span>
                <span className="text-xs text-[#94A3B8] mt-1.5 block">Experience Match</span>
              </div>
              <div className="p-5 rounded-2xl bg-[#315FCE] text-white border border-[#60A5FA]/40 shadow-lg">
                <span className="text-3xl font-extrabold block">100%</span>
                <span className="text-xs text-white/90 mt-1.5 block font-bold">Final Score</span>
              </div>
            </div>
            <p className="text-xs sm:text-sm text-[#94A3B8] mt-8 pt-5 border-t border-white/10">
              The LLM does not determine the final ranking. Demographic proxies (College, Gap, Location, Gender) are mathematically excluded.
            </p>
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
                  Apply for the Senior Full-Stack Engineer opening (GH-2026-001), upload a resume with zero-PII privacy guarantee, and take the role assessment.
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
