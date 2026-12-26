import Modal from './components/Modal';
import SecondLook from './components/SecondLook';
import GuidedTour from './components/GuidedTour';
import HowYouAreJudged from './components/HowYouAreJudged';
import CandidateExplanation from './components/CandidateExplanation';
import EraseApplication from './components/EraseApplication';
import PrivateLink from './components/PrivateLink';
import AccountMenu from './components/AccountMenu';
import { SignInPage } from './components/SignInForm';
import { API_BASE, apiFetch, applicationLink, applicationToken, APPLICATION_PATH, DENIED, refusal } from './api';
import { useSession } from './session';
import WakingServer from './components/WakingServer';
import { lazy, Suspense, useState, useEffect, useMemo, useRef } from 'react';
import {
  Eye,
  Lock,
  Unlock,
  ShieldCheck,
  Activity,
  FileText,
  CheckCircle2,
  AlertTriangle,
  RefreshCw,
  Plus,
  RotateCcw,
  UserCheck,
  Check,
  X,
  ArrowRight,
  ArrowLeft,
  Briefcase,
  GitCommit,
  Scale,
  Edit3,
  Copy,
  CheckCheck,
  Sparkles,
  Info,
  Zap,
  Shield,
  BarChart3
} from 'lucide-react';

// Loaded when opened, so an applicant on a phone doesn't download the whole site.
const LandingPage = lazy(() => import('./components/LandingPage'));
const DecideFirst = lazy(() => import('./components/DecideFirst'));
const GovernancePanel = lazy(() => import('./components/GovernancePanel'));

/**
 * Semantic Match Heatmap cell styling.
 *
 * Reuses the palette already carried by the Evidence Consistency / Close Match
 * badges rather than introducing a new one:
 *   MATCHED -> the green "consistent" tokens
 *   PARTIAL -> the amber "mismatch" tokens
 *   UNCLEAR -> the same amber, outlined on white (weaker signal)
 *   MISSING -> the red-tinted "declined" tokens
 */
const HEATMAP_STATES = {
  MATCHED: { bg: "bg-good-line", text: "text-ink", border: "border-good-line", label: "Matched" },
  PARTIAL: { bg: "bg-warn-tint", text: "text-warn", border: "border-warn-line", label: "Partial" },
  UNCLEAR: { bg: "bg-panel", text: "text-warn", border: "border-dashed border-warn-line", label: "Unclear" },
  MISSING: { bg: "bg-bad-tint", text: "text-bad", border: "border-bad-line", label: "Missing" }
};

const heatmapStyle = (state) => HEATMAP_STATES[state] || HEATMAP_STATES.UNCLEAR;

// Render a stored weight as the percentage the console reports. `fallback` is the
// shipped value, used only until /evaluation-criteria has answered, so the chips
// never flash a figure that contradicts the formula actually in force.
const formatWeight = (weight, fallback) => {
  const value = typeof weight === "number" && isFinite(weight) ? weight : fallback;
  const pct = value * 100;
  return `${Number.isInteger(pct) ? pct : pct.toFixed(1)}%`;
};

/**
 * Parsing-integrity warning chip for a candidate whose resume text looks
 * suspect. Styled to match the existing Evidence Consistency badge in the
 * ranking table (same shape, same amber palette, same AlertTriangle icon)
 * rather than introducing a new visual language.
 *
 * Amber, not red: low-confidence extraction is a prompt to look, not an error.
 */
function ParsingIntegrityBadge({ status, reasons = [], className = "" }) {
  if (status !== "LOW_CONFIDENCE") return null;
  const tip = reasons.length
    ? reasons.join(" ")
    : "This resume may not have been extracted correctly.";
  return (
    <span
      title={tip}
      className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded font-medium bg-warn-tint text-warn border border-warn-line ${className}`}
    >
      <AlertTriangle className="w-3 h-3 text-warn" />
      <span>Check resume</span>
    </span>
  );
}

/**
 * "Account Confirmed" badge for a candidate who completed LinkedIn sign-in.
 *
 * The DB value stays identity_status === 'Verified' for backwards compatibility;
 * only the displayed label changes. LinkedIn's docs state that Sign In with
 * LinkedIn using OpenID Connect "does not verify user identities and should not
 * be marketed as such", so this must never read as identity verification.
 *
 * Styled deliberately unlike the score/rank chips so it can't be mistaken for
 * a ranking signal.
 */
function AccountConfirmedBadge({ confirmed, className = "" }) {
  if (!confirmed) return null;
  return (
    <span
      title="LinkedIn sign-in confirmed — never used in scoring or ranking."
      className={`text-xs px-2 py-0.5 rounded-full font-sans font-semibold bg-panel text-[#0077B5] border border-dashed border-[#0077B5] inline-flex items-center gap-1 align-middle ${className}`}
    >
      <span aria-hidden="true">&#10003;</span>
      <span>Account Confirmed</span>
    </span>
  );
}

const DEFAULT_SAMPLE_JD_TEXT = `Role: Senior Full-Stack AI/Python Engineer
Company: CloudScale AI
Experience: 4+ years of relevant software engineering experience

Requirements & Qualifications:
- Strong proficiency in Python, FastAPI, and asynchronous backend development
- Hands-on experience with modern frontend frameworks, specifically React and TypeScript
- Robust SQL and database modeling skills (PostgreSQL / SQLite)
- Practical knowledge of Cloud Architecture (AWS / Docker / Kubernetes)
- Experience designing scalable distributed System Design architectures
- Familiarity with Machine Learning workflows and inference pipelines
- Strong technical Communication and collaborative problem-solving skills`;

// A missing score is shown as missing, never as a stand-in number.
const percent = (value) => (value == null ? "Not available" : `${Math.round(value * 100)}%`);
// The matcher writes "Proficiency in X" when a skill is listed with nothing behind it.
// That is not resume text, so it is never quoted as if it were.
const LISTED_ONLY = /(^|: )Proficiency in [^.]*\.?$|^Candidate profile confirms verified competency in |^Direct skill confirmed: |^Skill: |^Proficient in |^General engineering background$/;
const quotable = (text) => (text && !LISTED_ONLY.test(text.trim()) ? text : "");

const SOURCES = {
  demo: "Written by hand for this demo",
  rules: "Picked from the resume by keyword rules",
  uploaded: "Supplied in an uploaded data file",
  resume: "Quoted from the resume",
};
const sourceOf = (line, sources) => {
  const code = sources?.lines[line.trim()] || sources?.resume_text;
  if (!code) return "Source not recorded";
  return code.startsWith("gemini:") ? `Extracted by Gemini (${code.slice(7)})` : SOURCES[code] || "Source not recorded";
};

const MIN_REASON = 10; // characters; the server checks this too

export default function App() {
  // Navigation & Route State
  const [currentPath, setCurrentPath] = useState(window.location.pathname);

  // Change the URL for an overlay (e.g. the verification modal) without scrolling.
  const setRouteQuietly = (path) => {
    if (window.location.pathname !== path) {
      window.history.pushState({}, "", path);
    }
    setCurrentPath(path);
  };

  const navigate = (path) => {
    window.history.pushState({}, "", path);
    setCurrentPath(path);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  
  // Extract candidate apply route param if present: /apply/:jobId
  const isCandidateRoute = currentPath.startsWith("/apply");

  // /hr/verification/:id — the candidate verification screen as a real route, so a
  // refresh (or the LinkedIn OAuth redirect landing cold) restores the modal.
  // Must live under /hr: any path outside /apply and /hr renders the landing page.
  const verificationRouteMatch = currentPath.match(/^\/hr\/verification\/(\d+)\/?$/);
  const verificationRouteId = verificationRouteMatch ? parseInt(verificationRouteMatch[1], 10) : null;
  const candidateJobIdParam = isCandidateRoute ? currentPath.replace("/apply/", "").replace("/apply", "").trim() : null;
  const isHrRoute = currentPath.startsWith("/hr");
  const isLandingRoute = !isCandidateRoute && !isHrRoute;

  const session = useSession();
  const [tourDone, setTourDone] = useState(new Set());
  const markTour = (step) => setTourDone((done) => (done.has(step) ? done : new Set([...done, step])));
  const hrOpen = session.ready && !session.locked;

  // ==========================================
  // HR WORKFLOW STATE
  // ==========================================
  const [stage, setStage] = useState("jobs-dashboard");
  const [activeTab, setActiveTab] = useState("ranking");

  // Active Job & Criteria
  const [jobsList, setJobsList] = useState([]);
  // The real, stored scoring formula. The weights and the lock badge used to be
  // written into the markup by hand, so the console asserted "50/30/20, locked"
  // even when the stored row said otherwise.
  const [criteria, setCriteria] = useState(null);
  const [activeJob, setActiveJob] = useState(null);
  const [jobTitle, setJobTitle] = useState("Senior Full-Stack AI/Python Engineer");
  const [jobDescriptionText, setJobDescriptionText] = useState(DEFAULT_SAMPLE_JD_TEXT);
  const [requiredSkills, setRequiredSkills] = useState([
    "Python", "React", "SQL", "FastAPI", "Machine Learning", "System Design", "Cloud/AWS", "Communication"
  ]);
  const [preferredSkills, setPreferredSkills] = useState(["Docker", "Kubernetes", "GraphQL", "TypeScript"]);
  const [minExperience, setMinExperience] = useState(4.0);
  const [newSkillInput, setNewSkillInput] = useState("");
  const [newPreferredSkillInput, setNewPreferredSkillInput] = useState("");
  const [jdAnalyzing, setJdAnalyzing] = useState(false);

  // Edit Role Modal State
  const [editingJob, setEditingJob] = useState(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editReqSkills, setEditReqSkills] = useState([]);
  const [editPrefSkills, setEditPrefSkills] = useState([]);
  const [editMinExp, setEditMinExp] = useState(3.0);
  const [editNewReqSkill, setEditNewReqSkill] = useState("");
  const [editNewPrefSkill, setEditNewPrefSkill] = useState("");
  const [editAnalyzing, setEditAnalyzing] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);

  // Core Data
  const [rankingData, setRankingData] = useState(null);
  const [loading, setLoading] = useState(false);
  // Candidate Selection Workflow State
  const [selectedCandidates, setSelectedCandidates] = useState([]);
  const [selectedCandidateIds, setSelectedCandidateIds] = useState(new Set());

  const [overrides, setOverrides] = useState([]);
  const [identityAudit, setIdentityAudit] = useState(null);

  // Decision Inspector Modal
  const [inspectCandidate, setInspectCandidate] = useState(null);

  const [inspectorActiveTab, setInspectorActiveTab] = useState("ai-evidence");

  // Resume Stability Audit (candidate-level). Read-only with respect to the
  // candidate's production record: the backend evaluates perturbations in memory.
  const [stabilityData, setStabilityData] = useState(null);
  const [stabilityLoading, setStabilityLoading] = useState(false);
  const [stabilityError, setStabilityError] = useState(null); // "ai-evidence" | "decision-logic" | "timeline" | "xray"
  const [candidateEvidenceData, setCandidateEvidenceData] = useState(null);
  const [xrayActive, setXrayActive] = useState(false);
  const [xrayData, setXrayData] = useState(null);
  const [xrayLoading, setXrayLoading] = useState(false);
  const [candidateTimeline, setCandidateTimeline] = useState([]);

  const [evidenceSources, setEvidenceSources] = useState(null);
  // Resume Re-Read State
  const [reanalyzing, setReanalyzing] = useState(false);
  const [reanalysisResult, setReanalysisResult] = useState(null);
  const [reanalysisError, setReanalysisError] = useState(null);
  const [learningData, setLearningData] = useState(null);
  const [learningLoading, setLearningLoading] = useState(false);
  const [evaluationData, setEvaluationData] = useState(null);
  const [evaluatingSystem, setEvaluatingSystem] = useState(false);
  const [feedbackHistory, setFeedbackHistory] = useState([]);
  const [evidenceFeedbackReq, setEvidenceFeedbackReq] = useState(null);
  const [evidenceFeedbackComment, setEvidenceFeedbackComment] = useState('');
  const [submittingEvidenceFb, setSubmittingEvidenceFb] = useState(false);

  const [showBlindScreeningExplanation, setShowBlindScreeningExplanation] = useState(false);

  // Identity Reveals
  const [revealedIds, setRevealedIds] = useState(new Set());
  const [revealedIdentitiesMap, setRevealedIdentitiesMap] = useState({});
  const [revealingCandidateId, setRevealingCandidateId] = useState(null);

  // Recruiter Decision Dialog
  const [decisionModalCandidate, setDecisionModalCandidate] = useState(null);
  const [recruiterChoice, setRecruiterChoice] = useState(null);
  const [overrideReason, setOverrideReason] = useState("");
  const [applicantMessage, setApplicantMessage] = useState("");

  // Override Auditor
  const [auditResult, setAuditResult] = useState(null);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditGroupA, setAuditGroupA] = useState("has_gap");
  const [auditGroupB, setAuditGroupB] = useState("no_gap");

  // Toast
  const [statusMessage, setStatusMessage] = useState(null);

  // ==========================================
  // CANDIDATE STANDALONE PORTAL STATE
  // ==========================================
  const [candidateJob, setCandidateJob] = useState(null);
  const [candidateJobLoading, setCandidateJobLoading] = useState(false);
  const [candidateUnreachable, setCandidateUnreachable] = useState(false);
  const [candidateJobNotFound, setCandidateJobNotFound] = useState(false);
  const [candidateStage, setCandidateStage] = useState("apply-form");

  // Reservation & Accommodation (protected attributes). Confidential and stored
  // through a separate endpoint; never part of the merit/screening payload.
  const [protCommunity, setProtCommunity] = useState("");
  const [protCommunityRef, setProtCommunityRef] = useState("");
  const [protDisabilityStatus, setProtDisabilityStatus] = useState("");
  const [protDisabilityCategory, setProtDisabilityCategory] = useState("");
  const [protDisabilityPct, setProtDisabilityPct] = useState("");
  const [protUdidRef, setProtUdidRef] = useState("");
  const [protAccommodation, setProtAccommodation] = useState("");
  const [protConsent, setProtConsent] = useState(false);
  const [candidateName, setCandidateName] = useState("");
  const [candidateEmail, setCandidateEmail] = useState("");
  const [candidatePhone, setCandidatePhone] = useState("");
  const [candidateLocation, setCandidateLocation] = useState("");
  const [candidateResumeFile, setCandidateResumeFile] = useState(null);
  const [candidateUploading, setCandidateUploading] = useState(false);
  const [currentCandidateId, setCurrentCandidateId] = useState(null);
  const [candidateLinkInvalid, setCandidateLinkInvalid] = useState(false);


  const [candidateExtractedData, setCandidateExtractedData] = useState(null);
  const [candidateAssessmentQuestions, setCandidateAssessmentQuestions] = useState([]);
  const [candidateAnswers, setCandidateAnswers] = useState({});
  const [submittingAssessment, setSubmittingAssessment] = useState(false);

  // Close-Match Evidence Diff (two candidates side by side)
  const [comparePair, setComparePair] = useState(null);   // { a, b } candidate ids
  const [compareData, setCompareData] = useState(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState(null);

  // Recruiter Bias Fingerprint (all proxy-group comparisons at once)
  const [fingerprint, setFingerprint] = useState(null);
  const [fingerprintLoading, setFingerprintLoading] = useState(false);
  const [fingerprintError, setFingerprintError] = useState(null);

  // Audit Report Export (PDF / CSV)
  const [exportingReport, setExportingReport] = useState(null); // 'pdf' | 'csv' | null

  // Semantic Match Heatmap (candidates x required skills)
  const [heatmapData, setHeatmapData] = useState(null);
  const [heatmapLoading, setHeatmapLoading] = useState(false);
  const [heatmapError, setHeatmapError] = useState(null);
  const [heatmapCell, setHeatmapCell] = useState(null); // { candidate_id, blind_label, cell, rect }
  const heatmapPopoverRef = useRef(null);
  // The job on screen now. A slow reply about another job must not land under this one's title.
  const jobOnScreen = useRef(null);
  jobOnScreen.current = activeJob?.id;
  const isStale = (jobId) => Boolean(jobId && jobOnScreen.current && jobId !== jobOnScreen.current);

  // Close the cell popover on Escape, a click outside it, or any scroll
  // (it is fixed-positioned against the cell's on-screen rect).
  useEffect(() => {
    if (!heatmapCell) return;
    const onKey = (e) => { if (e.key === "Escape") setHeatmapCell(null); };
    const onDown = (e) => {
      if (heatmapPopoverRef.current?.contains(e.target)) return;
      if (e.target.closest?.("[data-heatmap-cell]")) return;
      setHeatmapCell(null);
    };
    const onScroll = (e) => {
      if (heatmapPopoverRef.current?.contains(e.target)) return;
      setHeatmapCell(null);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
    };
  }, [heatmapCell]);

  // Consent-Based Verification State
  const [verifications, setVerifications] = useState({});
  const [requestingVerificationCandidate, setRequestingVerificationCandidate] = useState(null);
  const [activeVerificationRequest, setActiveVerificationRequest] = useState(null);
  const [isVerificationRequestModalOpen, setIsVerificationRequestModalOpen] = useState(false);
  const [isCandidateConsentModalOpen, setIsCandidateConsentModalOpen] = useState(false);
  const [mockLinkedInStep, setMockLinkedInStep] = useState(0);
  // Notice shown inside the LinkedIn step: sign-in unconfigured, or a failed attempt.
  const [linkedInNotice, setLinkedInNotice] = useState(null); // { type: 'fallback'|'error', message }
  const [startingLinkedIn, setStartingLinkedIn] = useState(false);
  const [uploadingDoc, setUploadingDoc] = useState(false);
  const [analyzingDoc, setAnalyzingDoc] = useState(false);
  
  // True once the candidate has completed LinkedIn sign-in. Reads the existing
  // DB value ('Verified'); the displayed label is "Account Confirmed".
  const isAccountConfirmed = (candidateId) =>
    verifications[candidateId]?.linkedin?.identity_status === "Verified";

  // Open the candidate verification screen AND push /verification/:id, so the
  // screen survives a refresh and is a shareable/returnable URL.
  const openVerificationScreen = (data, { push = true } = {}) => {
    if (!data?.id) {
      showNotification("No verification request exists for this candidate yet.", "error");
      return;
    }
    setActiveVerificationRequest(data);
    setMockLinkedInStep(data?.linkedin?.identity_status === "Verified" ? 3 : 0);
    setIsCandidateConsentModalOpen(true);
    if (push && currentPath !== `/hr/verification/${data.id}`) {
      setRouteQuietly(`/hr/verification/${data.id}`);
    }
  };

  // Close the screen and return to the HR portal, dropping the route.
  const closeVerificationScreen = () => {
    setIsCandidateConsentModalOpen(false);
    setLinkedInNotice(null);
    if (verificationRouteId !== null) {
      setRouteQuietly("/hr");
    }
  };

  // Open the side-by-side evidence diff for any two candidates. Close-matched
  // pairs are the common case, but any pair is allowed -- the endpoint reports
  // is_close_match for context rather than gating on it.
  const openCompare = async (idA, idB) => {
    if (!idA || !idB || idA === idB) return;
    setComparePair({ a: idA, b: idB });
    setCompareData(null);
    setCompareError(null);
    setCompareLoading(true);
    try {
      const res = await apiFetch(
        `${API_BASE}/candidates/compare?candidate_a=${encodeURIComponent(idA)}&candidate_b=${encodeURIComponent(idB)}`
      );
      if (!res.ok) {
        let detail = `Comparison failed (HTTP ${res.status})`;
        try {
          const body = await res.json();
          if (body?.detail) detail = body.detail;
        } catch (e) {
          /* non-JSON error body */
        }
        throw new Error(detail);
      }
      setCompareData(await res.json());
    } catch (e) {
      setCompareError(e?.message || "Could not compare these candidates.");
    } finally {
      setCompareLoading(false);
    }
  };

  const closeCompare = () => {
    setComparePair(null);
    setCompareData(null);
    setCompareError(null);
  };

  // One request covers every qualifying proxy-group pair plus the identity-reveal
  // divergence figures, replacing a manual pair-at-a-time call for each combination.
  const fetchBiasFingerprint = async () => {
    setFingerprintLoading(true);
    setFingerprintError(null);
    try {
      const res = await apiFetch(`${API_BASE}/override-audit/summary`);
      if (!res.ok) throw new Error(`Request failed (HTTP ${res.status})`);
      setFingerprint(await res.json());
    } catch (e) {
      setFingerprintError(e?.message || "Could not load the bias fingerprint.");
      setFingerprint(null);
    } finally {
      setFingerprintLoading(false);
    }
  };

  // Download the compiled audit report. The endpoint streams the file with a
  // Content-Disposition filename, so fetch it as a blob and click a temporary
  // anchor -- that keeps it a real download rather than a navigation, and works
  // even though the API lives on a different origin from the SPA.
  const handleExportAuditReport = async (format) => {
    const targetJob = activeJob?.id || activeJob?.job_code || rankingData?.job_code || "job_001";
    setExportingReport(format);
    try {
      const res = await apiFetch(`${API_BASE}/job/${targetJob}/audit-report?format=${format}`);
      if (!res.ok) {
        let detail = `Report generation failed (HTTP ${res.status})`;
        try {
          const body = await res.json();
          if (body?.detail) detail = body.detail;
        } catch (e) {
          /* non-JSON error body */
        }
        throw new Error(detail);
      }

      const blob = await res.blob();

      // Prefer the filename the backend chose, falling back to a local one.
      const disposition = res.headers.get("Content-Disposition") || "";
      const match = disposition.match(/filename="?([^";]+)"?/i);
      const stamp = new Date().toISOString().slice(0, 10);
      const filename = match ? match[1] : `glassbox-audit-${targetJob}-${stamp}.${format}`;

      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      // Release the object URL once the browser has taken the blob.
      setTimeout(() => window.URL.revokeObjectURL(url), 1000);

      showNotification(`Audit report exported as ${format.toUpperCase()}.`, "success");
    } catch (e) {
      showNotification(e?.message || "Could not export the audit report.", "error");
    } finally {
      setExportingReport(null);
    }
  };

  // N candidates x M requirements of embedding work, so this can take a few
  // seconds on a large shortlist -- the view renders a skeleton grid meanwhile.
  const fetchSemanticHeatmap = async (jobId = null) => {
    const targetJob = jobId || activeJob?.id || activeJob?.job_code || rankingData?.job_code || "job_001";
    setHeatmapLoading(true);
    setHeatmapError(null);
    setHeatmapCell(null);
    try {
      const res = await apiFetch(`${API_BASE}/job/${targetJob}/semantic-heatmap`);
      if (!res.ok) throw new Error(`Request failed (HTTP ${res.status})`);
      const data = await res.json();
      setHeatmapData(data);
    } catch (e) {
      setHeatmapError(e?.message || "Could not load the semantic heatmap.");
      setHeatmapData(null);
    } finally {
      setHeatmapLoading(false);
    }
  };

  const fetchVerificationStatus = async (candidateId) => {
    try {
      const targetJob = activeJob?.id || activeJob?.job_code || rankingData?.job_code || "job_001";
      const res = await apiFetch(`${API_BASE}/verification/${candidateId}?job_id=${targetJob}`);
      if (res.ok) {
        const data = await res.json();
        setVerifications(prev => ({ ...prev, [candidateId]: data }));
        if (activeVerificationRequest?.candidate_id === candidateId) {
          setActiveVerificationRequest(data);
        }
      } else {
        setVerifications(prev => ({ ...prev, [candidateId]: { status: "Not Requested" } }));
      }
    } catch (e) {
      console.error(e);
    }
  };

  const handleRequestVerification = async (candidateId, jobId) => {
    try {
      const res = await apiFetch(`${API_BASE}/verification/request`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ candidate_id: candidateId, job_id: jobId })
      });
      if (res.ok) {
        showNotification("Verification request sent successfully.", "success");
        await fetchVerificationStatus(candidateId);
        setIsVerificationRequestModalOpen(false);
      } else {
        const err = await res.json();
        showNotification(err.detail || "Failed to request verification", "error");
      }
    } catch (e) {
      showNotification("Error requesting verification", "error");
    }
  };

  const handleProvideConsent = async (reqId, candidateId) => {
    try {
      const res = await apiFetch(`${API_BASE}/verification/${reqId}/consent`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ consent: true })
      });
      if (res.ok) {
        showNotification("Consent granted.", "success");
        await fetchVerificationStatus(candidateId);
      }
    } catch (e) {
      console.error(e);
    }
  };

  // Sign In with LinkedIn using OpenID Connect.
  // NOTE: this flow confirms control of a LinkedIn account. Per LinkedIn's own
  // documentation it "does not verify user identities and should not be marketed
  // as such", so all copy below says "Sign-In Confirmed", never "Verified".
  const handleConnectLinkedIn = async (reqId) => {
    if (!reqId) return;
    setLinkedInNotice(null);
    setStartingLinkedIn(true);
    try {
      // Probe first: if credentials aren't configured the backend answers 200 JSON
      // with configured:false instead of redirecting, so the demo never breaks.
      // redirect:"manual" -- when LinkedIn is configured the backend answers with a
      // 302 to linkedin.com. Following it inside apiFetch() is a cross-origin hop the
      // browser blocks (CORS), which used to surface as "Could not reach the
      // verification service". An unfollowed redirect comes back as an
      // opaqueredirect response, which is our cue to hand the whole page over.
      const res = await apiFetch(`${API_BASE}/auth/linkedin/login?req_id=${reqId}`, {
        redirect: "manual"
      });

      if (res.type === "opaqueredirect" || res.status === 0 || (res.status >= 300 && res.status < 400)) {
        window.location.href = `${API_BASE}/auth/linkedin/login?req_id=${reqId}`;
        return;
      }

      let data = null;
      try {
        data = await res.json();
      } catch (e) {
        data = null;
      }

      if (data && data.configured === false) {
        // Graceful fallback: stay on the manual document-verification path.
        setLinkedInNotice({ type: "fallback", message: data.message });
        setStartingLinkedIn(false);
        return;
      }

      if (!res.ok) {
        const detail = (data && data.detail) || "Unable to start LinkedIn sign-in.";
        setLinkedInNotice({ type: "error", message: detail });
        showNotification(detail, "error");
        setStartingLinkedIn(false);
        return;
      }

      // Configured and authorized: hand the browser to the backend redirect.
      window.location.href = `${API_BASE}/auth/linkedin/login?req_id=${reqId}`;
    } catch (e) {
      setLinkedInNotice({
        type: "error",
        message: "Could not reach the verification service. Use manual document verification instead."
      });
      setStartingLinkedIn(false);
    }
  };

  // Human-readable reasons for a failed OpenID Connect round trip.
  const LINKEDIN_ERROR_REASONS = {
    invalid_state: "The sign-in session expired or could not be validated. Please try again.",
    missing_state: "The sign-in session was missing. Please try again.",
    missing_code: "LinkedIn did not return an authorization code.",
    user_cancelled_login: "LinkedIn sign-in was cancelled.",
    user_cancelled_authorize: "Authorization was declined on the LinkedIn consent screen.",
    invalid_grant: "LinkedIn rejected the authorization code. Please try again.",
    consent_not_granted: "Candidate consent is required before LinkedIn sign-in.",
    token_exchange_failed: "Could not complete the LinkedIn token exchange.",
    token_request_failed: "Could not reach LinkedIn to complete sign-in.",
    userinfo_failed: "Could not read the LinkedIn account details.",
    userinfo_request_failed: "Could not reach LinkedIn to read account details.",
    missing_subject: "LinkedIn did not return an account identifier.",
    persist_failed: "The confirmation could not be saved. Please try again."
  };

  const handleUploadSupportingDoc = async (reqId, candidateId, filename, type) => {
    setUploadingDoc(true);
    setTimeout(async () => {
      try {
        const res = await apiFetch(`${API_BASE}/verification/${reqId}/document?filename=${encodeURIComponent(filename)}&document_type=${encodeURIComponent(type)}`, {
          method: "POST"
        });
        if (res.ok) {
          showNotification("Evidence document uploaded successfully.", "success");
          await fetchVerificationStatus(candidateId);
        }
      } catch (e) {
        console.error(e);
      } finally {
        setUploadingDoc(false);
      }
    }, 1000);
  };

  const handleAnalyzeEvidence = async (reqId, candidateId) => {
    setAnalyzingDoc(true);
    try {
      const res = await apiFetch(`${API_BASE}/verification/${reqId}/analyze`, {
        method: "POST"
      });
      if (res.ok) {
        showNotification("Verification analysis complete.", "success");
        await fetchVerificationStatus(candidateId);
        // Refresh timeline
        const timeRes = await apiFetch(`${API_BASE}/candidate/${candidateId}/timeline`);
        if (timeRes.ok) {
          const timeData = await timeRes.json();
          setCandidateTimeline(timeData.timeline || []);
        }
        await fetchRanking(activeJob?.id);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setAnalyzingDoc(false);
    }
  };

  const handleReviewVerification = async (reqId, candidateId, action, notes) => {
    try {
      const res = await apiFetch(`${API_BASE}/verification/${reqId}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, notes })
      });
      if (res.ok) {
        showNotification(`Verification action recorded: ${action}`, "success");
        await fetchVerificationStatus(candidateId);
      }
    } catch (e) {
      console.error(e);
    }
  };

  useEffect(() => {
    const handlePopState = () => {
      setCurrentPath(window.location.pathname);
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  // Hydrate the candidate verification screen from the /hr/verification/:id route.
  //
  // Runs on every route change, which covers three entry points:
  //   1. A refresh while the screen is open  -> modal state is restored.
  //   2. The LinkedIn OAuth callback redirect -> ?linkedin=success|error is read.
  //   3. A pasted/bookmarked /verification/:id URL on a cold load.
  //
  // The verification row is re-read from the backend by request id, so the
  // restored screen always reflects linkedin_verifications as it stands in the DB.
  useEffect(() => {
    if (verificationRouteId === null || !hrOpen) return;

    let cancelled = false;

    const hydrate = async () => {
      const params = new URLSearchParams(window.location.search);
      const outcome = params.get("linkedin");
      const reason = params.get("reason");

      // Strip the OAuth params immediately so a refresh can't replay the toast,
      // while keeping the /verification/:id path itself intact.
      if (outcome) {
        window.history.replaceState({}, "", `/hr/verification/${verificationRouteId}`);
      }

      try {
        const res = await apiFetch(`${API_BASE}/verification/by-request/${verificationRouteId}`);
        if (!res.ok) {
          if (!cancelled) {
            showNotification("That verification request could not be found.", "error");
            setRouteQuietly("/hr");
          }
          return;
        }
        const data = await res.json();
        if (cancelled) return;

        setVerifications((prev) => ({ ...prev, [data.candidate_id]: data }));
        // push:false — we're already at this URL; pushing again would stack history.
        openVerificationScreen(data, { push: false });

        if (outcome === "success") {
          setMockLinkedInStep(3);
          setLinkedInNotice(null);
          showNotification("LinkedIn Sign-In Confirmed.", "success");
        } else if (outcome === "error") {
          setMockLinkedInStep(data?.linkedin?.identity_status === "Verified" ? 3 : 0);
          const message =
            LINKEDIN_ERROR_REASONS[reason] ||
            "LinkedIn sign-in could not be completed. You can continue with manual document verification.";
          setLinkedInNotice({ type: "error", message });
          showNotification(message, "error");
        }
      } catch (e) {
        if (!cancelled) {
          showNotification("Could not load the verification request.", "error");
        }
      }
    };

    hydrate();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [verificationRouteId, hrOpen]);

  useEffect(() => {
    if (isCandidateRoute) {
      // Once the server is awake, so a sleeping one is not taken for a missing job.
      if (session.ready) fetchCandidateJobDetails(candidateJobIdParam);
    } else if (hrOpen) {
      // /verification/:id renders the HR portal behind the modal, so it loads
      // the same dashboard data as the root route.
      fetchJobsList();
      fetchCriteria();
      fetchOverrides();
      fetchIdentityAudit();
    }
  }, [isCandidateRoute ? `apply:${candidateJobIdParam}:${session.ready}` : `hr:${hrOpen}`]);

  // Pasting another private link changes only the "#" part, which does not reload.
  useEffect(() => {
    const changed = () => window.location.pathname === APPLICATION_PATH && window.location.reload();
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);

  useEffect(() => {
    const denied = (e) => showNotification(e.detail, "error");
    window.addEventListener(DENIED, denied);
    return () => window.removeEventListener(DENIED, denied);
  }, []);

  const showNotification = (msg, type = "success") => {
    setStatusMessage({ text: msg, type });
    setTimeout(() => setStatusMessage(null), 3500);
  };

  // CANDIDATE APPLICATION HANDLERS
  const fetchCandidateJobDetails = async (jobIdOrCode) => {
    setCandidateJobLoading(true);
    setCandidateJobNotFound(false);
    setCandidateUnreachable(false);
    try {
      let idToFetch = jobIdOrCode || "GH-2026-001";
      // A private link: reopen the application where it was left.
      if (window.location.pathname === APPLICATION_PATH) {
        const own = await apiFetch(`${API_BASE}/application`);
        if (own.status >= 500) throw new Error("Server not available");
        if (!own.ok) {
          setCandidateLinkInvalid(own.status === 401);
          setCandidateJobNotFound(true);
          return;
        }
        const application = await own.json();
        idToFetch = application.job_id;
        setCurrentCandidateId(application.candidate_id);
        setCandidateStage(application.stages.assessment_completed ? "submitted" : "assessment");
      }
      const res = await apiFetch(`${API_BASE}/job/${idToFetch}`);
      if (res.status >= 500) throw new Error("Server not available");
      if (!res.ok) {
        setCandidateJobNotFound(true);
        return;
      }
      const data = await res.json();
      setCandidateJob(data);
      
      const aRes = await apiFetch(`${API_BASE}/job/${data.job_code || data.id}/assessment`);
      if (aRes.ok) {
        const aData = await aRes.json();
        setCandidateAssessmentQuestions(aData.questions || []);
      }
    } catch (e) {
      setCandidateUnreachable(true);
    } finally {
      setCandidateJobLoading(false);
    }
  };

  


  const chooseResume = (file) => {
    if (!file) return;
    if (!/\.(pdf|docx)$/i.test(file.name)) {
      showNotification("Please choose a PDF or Word (.docx) file.", "error");
      return;
    }
    if (file.size > 4 * 1024 * 1024) {
      showNotification("That file is larger than 4 MB.", "error");
      return;
    }
    setCandidateResumeFile(file);
    setCandidateExtractedData(null);
  };

  // Build a minimal but genuine single-page PDF with a real text layer.
  // The sample profile used to wrap plain text in a Blob labelled
  // application/pdf; pymupdf can't open that, so the upload fell into the
  // "PDF parsing notice" path and was (correctly) flagged by the parsing
  // integrity check, with junk skills extracted. A real PDF exercises the same
  // extraction path as a genuine upload. ASCII-only, so string length == bytes.
  const buildSamplePdf = (lines, whiteLines = []) => {
    const esc = (t) => t.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");
    const content = [
      "BT", "/F1 11 Tf", "15 TL", "72 740 Td",
      ...lines.map((l, i) => (i === 0 ? `(${esc(l)}) Tj` : `T* (${esc(l)}) Tj`)),
      ...(whiteLines.length ? ["1 1 1 rg", ...whiteLines.map((l) => `T* (${esc(l)}) Tj`)] : []),
      "ET"
    ].join("\n");
    const objects = [
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
      `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
      "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    ];
    let pdf = "%PDF-1.4\n";
    const offsets = [];
    objects.forEach((obj, i) => {
      offsets.push(pdf.length);
      pdf += `${i + 1} 0 obj\n${obj}\nendobj\n`;
    });
    const xrefAt = pdf.length;
    pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
    offsets.forEach((o) => { pdf += `${String(o).padStart(10, "0")} 00000 n \n`; });
    pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefAt}\n%%EOF`;
    return pdf;
  };

  // The keyword trick some applicants are taught online: words in white, invisible
  // on the page, for screening software to pick up.
  const handleLoadHiddenTextSample = () => {
    const pdf = buildSamplePdf([
      "Sam Carter",
      "Warehouse Assistant",
      "Email: sam.carter@example.com",
      "",
      "3 years of experience packing orders and keeping stock records in Python."
    ], ["React SQL FastAPI Docker Kubernetes AWS System Design Machine Learning 15 years of experience"]);
    setCandidateName("Sam Carter");
    setCandidateEmail("sam.carter@example.com");
    setCandidatePhone("");
    setCandidateLocation("");
    setCandidateResumeFile(new File([pdf], "sam_carter_resume.pdf", { type: "application/pdf" }));
    setCandidateExtractedData(null);
    showNotification("This sample hides eight skills and 15 years in white text. Send it to see what counts.", "info");
  };

  const handleLoadSampleCandidatePDF = () => {
    const sampleBlob = new Blob([
      buildSamplePdf([
        "Alex Rivera",
        "Senior Software Engineer",
        "Email: alex.rivera@example.com",
        "",
        "5+ years of experience building Python, FastAPI, and React web applications.",
        "Designed distributed PostgreSQL architectures and AWS cloud microservices.",
        "Led a team of 4 engineers building machine learning data pipelines."
      ])
    ], { type: "application/pdf" });
    const sampleFile = new File([sampleBlob], "alex_rivera_resume.pdf", { type: "application/pdf" });
    setCandidateName("Alex Rivera");
    setCandidateEmail("alex.rivera@example.com");
    setCandidatePhone("+1 (415) 555-0199");
    setCandidateLocation("San Francisco, CA");
    setCandidateResumeFile(sampleFile);
    setCandidateExtractedData(null);
    showNotification("Loaded sample resume for testing", "info");
  };

  const handleCandidateResumeAnalyze = async () => {
    if (!candidateName.trim() || !candidateEmail.trim()) {
      showNotification("Please provide your full name and email", "error");
      return;
    }
    if (!candidateResumeFile) {
      showNotification("Please choose a resume first", "error");
      return;
    }

    // A declaration is anything other than blank / "Prefer not to disclose".
    const declaredProtected = [protCommunity, protDisabilityStatus].some(
      (v) => v && v !== "Prefer not to disclose"
    ) || [protCommunityRef, protDisabilityCategory, protUdidRef, protAccommodation, protDisabilityPct]
      .some((v) => String(v || "").trim() !== "");

    if (declaredProtected && !protConsent) {
      showNotification(
        "Please tick consent to store your reservation / accommodation details, or leave them blank.",
        "error"
      );
      return;
    }

    setCandidateUploading(true);
    const formData = new FormData();
    formData.append("name", candidateName);
    formData.append("email", candidateEmail);
    formData.append("phone", candidatePhone || "");
    formData.append("location", candidateLocation || "");
    formData.append("job_id", candidateJob?.id || "job_001");
    formData.append("resume_file", candidateResumeFile);

    try {
      const res = await apiFetch(`${API_BASE}/candidate/apply`, {
        method: "POST",
        body: formData,
      });
      if (res.ok) {
        const data = await res.json();
        setCurrentCandidateId(data.candidate_id);
        setCandidateExtractedData(data);
        // The address becomes the private link, so a refresh or bookmark returns here.
        window.history.replaceState({}, "", applicationLink(data.application_token));
        showNotification("Received. Check what we read from your resume below.", "success");

        // Separate call to the separate compliance endpoint: these values are
        // never part of the application payload used for screening.
        if (declaredProtected || protConsent) {
          try {
            const saved = await apiFetch(`${API_BASE}/candidate/${data.candidate_id}/protected-attributes`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                community_category: protCommunity || null,
                community_certificate_ref: protCommunityRef || null,
                disability_status: protDisabilityStatus || null,
                disability_category: protDisabilityCategory || null,
                disability_percentage: protDisabilityPct === "" ? null : Number(protDisabilityPct),
                udid_certificate_ref: protUdidRef || null,
                accommodation_request: protAccommodation || null,
                consent_given: protConsent
              })
            });
            if (!saved.ok) throw new Error("Declaration refused");
          } catch (e) {
            showNotification("Your application was submitted, but the reservation details could not be saved.", "error");
          }
        }
      } else {
        throw new Error(await refusal(res, "Failed to process resume"));
      }
    } catch (err) {
      showNotification("Your application was not sent: " + err.message, "error");
    } finally {
      setCandidateUploading(false);
    }
  };

  const handleSelectCandidateAnswer = (questionId, optionIndex) => {
    setCandidateAnswers(prev => ({
      ...prev,
      [questionId]: optionIndex
    }));
  };

  const handleSubmitCandidateAssessment = async () => {
    if (!currentCandidateId) return;
    setSubmittingAssessment(true);
    try {
      const res = await apiFetch(`${API_BASE}/candidate/assessment/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_id: currentCandidateId,
          answers: candidateAnswers
        })
      });
      if (res.ok) {
        setCandidateStage("submitted");
        showNotification("Application submitted successfully.", "success");
      } else {
        throw new Error(await refusal(res, "Please try again."));
      }
    } catch (err) {
      showNotification("Your assessment was not sent: " + err.message, "error");
    } finally {
      setSubmittingAssessment(false);
    }
  };

  // HR WORKSPACE HANDLERS
  const fetchCriteria = async () => {
    try {
      const res = await apiFetch(`${API_BASE}/evaluation-criteria`);
      if (res.ok) {
        setCriteria(await res.json());
      }
    } catch (e) {
      console.error(e);
    }
  };

  const fetchJobsList = async () => {
    try {
      const res = await apiFetch(`${API_BASE}/jobs`);
      if (res.ok) {
        const data = await res.json();
        setJobsList(data.jobs || []);
        if (data.jobs && data.jobs.length > 0) {
          setActiveJob(prev => prev || data.jobs[0]);
        }
      }
    } catch (e) {
      console.error(e);
    }
  };

  const fetchRanking = async (jobId = null) => {
    setLoading(true);
    try {
      const url = jobId ? `${API_BASE}/rank?job_id=${jobId}` : `${API_BASE}/rank`;
      const res = await apiFetch(url);
      if (!res.ok) throw new Error("Failed to fetch ranking");
      const data = await res.json();
      if (isStale(jobId)) return;
      setRankingData(data);
      if (data.job_title) setJobTitle(data.job_title);
      if (data.required_skills) setRequiredSkills(data.required_skills);
      if (data.min_experience) setMinExperience(data.min_experience);

      // Merge API-reported revealed IDs into existing set (never un-reveal)
      setRevealedIds(prev => {
        const merged = new Set(prev);
        data.results?.forEach(c => {
          if (c.identity_revealed) merged.add(c.candidate_id);
        });
        return merged;
      });

      // Re-fetch identity for any revealed candidates not already in the identities map
      setRevealedIdentitiesMap(prevMap => {
        const missingRevealed = data.results?.filter(
          c => c.identity_revealed && !prevMap[c.candidate_id]
        ) || [];
        if (missingRevealed.length === 0 || !session.can("identity")) return prevMap;
        // Fetch in background and update map
        missingRevealed.forEach(async c => {
          try {
            // A read, not another reveal: revealing again would add a false audit event.
            const iRes = await apiFetch(`${API_BASE}/candidate/${c.candidate_id}/identity`);
            if (iRes.ok) {
              const iData = await iRes.json();
              setRevealedIdentitiesMap(m => ({ ...m, [c.candidate_id]: iData }));
            }
          } catch (_) {}
        });
        return prevMap;
      });
    } catch (err) {
      console.error(err);
    } finally {
      if (!isStale(jobId)) setLoading(false);
    }
  };

  
  // ==========================================
  // CANDIDATE SELECTION & FINAL DECISION APIS
  // ==========================================
  const fetchSelections = async (jobId = null) => {
    const targetJob = jobId || activeJob?.id || activeJob?.job_code || "job_001";
    try {
      const res = await apiFetch(`${API_BASE}/job/${targetJob}/selections`);
      if (res.ok) {
        const data = await res.json();
        if (isStale(jobId)) return;
        const selections = data.selections || [];
        setSelectedCandidates(selections);
        setSelectedCandidateIds(new Set(selections.filter(s => s.status !== 'REJECTED').map(s => s.candidate_id)));
        if (session.can("identity")) selections.forEach(c => {
          fetchVerificationStatus(c.candidate_id);
        });
      }
    } catch (e) {
      console.error("Failed to fetch selections:", e);
    }
  };


  // Helper to resolve candidate selection state synchronously across all views
  const getCandidateSelectionState = (candId) => {
    if (!candId) return "UNSELECTED";
    const selRecord = selectedCandidates.find(s => s.candidate_id === candId);
    const isDeclined = Boolean(
      (selRecord && selRecord.status === 'REJECTED') ||
      (overrides.find(o => o.candidate_id === candId && !o.recruiter_decision))
    );
    if (isDeclined) return "DECLINED";
    if (selectedCandidateIds.has(candId) || (selRecord && (selRecord.status === 'SELECTED' || selRecord.status === 'FINAL_INTERVIEW'))) {
      return "SELECTED";
    }
    return "UNSELECTED";
  };

  const handleToggleSelection = async (candidateId) => {
    const cand = rankingData?.results?.find(c => c.candidate_id === candidateId);
    const currentState = getCandidateSelectionState(candidateId);

    // If candidate has Evidence Mismatch and is currently UNSELECTED, prompt for justification
    if (currentState === "UNSELECTED" && cand && cand.consistency && !cand.consistency.is_consistent) {
      handleOpenDecisionDialog(cand, true);
      return;
    }

    const targetJob = activeJob?.id || activeJob?.job_code || rankingData?.job_code || "job_001";
    try {
      const res = await apiFetch(`${API_BASE}/candidate/selection/toggle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: targetJob,
          candidate_id: candidateId
        })
      });
      if (res.ok) {
        const data = await res.json();
        if (data.selected) {
          setSelectedCandidateIds(prev => new Set([...prev, candidateId]));
          showNotification(data.message || `Candidate selected for review pool.`, "success");
        } else {
          setSelectedCandidateIds(prev => {
            const next = new Set(prev);
            next.delete(candidateId);
            return next;
          });
          showNotification(data.message || `Candidate removed from review pool.`, "info");
        }
        await fetchSelections(targetJob);
        await fetchOverrides();
        await fetchJobsList();
      } else if (res.status === 422 && cand) {
        handleOpenDecisionDialog(cand, true); // it goes against the recommendation, so it needs a reason
      } else {
        showNotification(await refusal(res, "Failed to update candidate selection"), "error");
      }
    } catch (e) {
      console.error("Toggle error:", e);
      showNotification("Failed to update candidate selection", "error");
    }
  };

  const handleUpdateSelectionStatus = async (candidateId, status, decision = null) => {
    const targetJob = activeJob?.id || activeJob?.job_code || "job_001";
    try {
      const res = await apiFetch(`${API_BASE}/candidate/selection/update-status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: targetJob,
          candidate_id: candidateId,
          status: status,
          final_decision: decision || status
        })
      });
      if (res.ok) {
        const data = await res.json();
        showNotification(data.message || `Candidate status updated to ${status}.`, "success");
        await fetchSelections(targetJob);
        await fetchJobsList();
        await fetchOverrides();
      } else {
        const cand = rankingData?.results?.find((c) => c.candidate_id === candidateId);
        if (res.status === 422 && cand) handleOpenDecisionDialog(cand, status !== "REJECTED");
        else showNotification(await refusal(res, "The status was not changed"), "error");
      }
    } catch (e) {
      showNotification("Failed to update final decision status", "error");
    }
  };

  const fetchOverrides = async () => {
    try {
      const res = await apiFetch(`${API_BASE}/overrides`);
      if (res.ok) {
        const data = await res.json();
        setOverrides(data);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const fetchIdentityAudit = async () => {
    try {
      const res = await apiFetch(`${API_BASE}/identity-audit`);
      if (res.ok) {
        const data = await res.json();
        setIdentityAudit(data);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleStartNewJobOpening = () => {
    setJobTitle("Senior Full-Stack Engineer");
    setJobDescriptionText(DEFAULT_SAMPLE_JD_TEXT);
    setRequiredSkills(["Python", "React", "SQL", "FastAPI", "System Design"]);
    setPreferredSkills(["Docker", "Kubernetes", "GraphQL", "TypeScript"]);
    setMinExperience(4.0);
    setStage("create-job-step1");
  };

  const handleExtractJobRequirements = async () => {
    if (!jobDescriptionText.trim()) {
      showNotification("Please enter a job description", "error");
      return;
    }
    setJdAnalyzing(true);
    try {
      const res = await apiFetch(`${API_BASE}/ai/analyze-jd`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: jobTitle,
          jd_text: jobDescriptionText,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.title || data.job_title) setJobTitle(data.title || data.job_title);
        if (data.required_skills) {
          const rawSkills = data.required_skills;
          const cleanSkills = rawSkills.map(s => typeof s === 'string' ? s : (s.skill || s.name || ''));
          setRequiredSkills(cleanSkills.filter(Boolean));
        }
        if (data.preferred_skills) {
          const rawPref = data.preferred_skills;
          const cleanPref = rawPref.map(s => typeof s === 'string' ? s : (s.skill || s.name || ''));
          setPreferredSkills(cleanPref.filter(Boolean));
        }
        if (data.min_experience !== undefined || data.minimum_experience !== undefined) {
          setMinExperience(data.min_experience !== undefined ? data.min_experience : data.minimum_experience);
        }
        setStage("create-job-step2");
        const missing = [!data.required_skills?.length && "skills", !(data.min_experience ?? data.minimum_experience) && "minimum experience"].filter(Boolean);
        if (missing.length) showNotification(`The description doesn't mention ${missing.join(" or ")}. Please add what you need.`, "info");
        else showNotification("Role requirements extracted.", "success");
      } else {
        // Never carry on with the example role's requirements.
        setRequiredSkills([]);
        setPreferredSkills([]);
        setMinExperience(0);
        setStage("create-job-step2");
        showNotification("Couldn't read the requirements. Please add them yourself.", "info");
      }
    } catch (err) {
      showNotification("Failed to extract role requirements", "error");
    } finally {
      setJdAnalyzing(false);
    }
  };

  const handleConfirmJobCreation = async () => {
    if (requiredSkills.length === 0) {
      showNotification("Please specify at least one required skill", "error");
      return;
    }
    try {
      const res = await apiFetch(`${API_BASE}/job/create`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: jobTitle,
          description: jobDescriptionText,
          required_skills: requiredSkills,
          preferred_skills: preferredSkills,
          min_experience: minExperience,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        const newJobObj = {
          id: data.job_id,
          job_code: data.job_code,
          title: data.title,
          description: data.description,
          required_skills: data.required_skills,
          preferred_skills: data.preferred_skills,
          min_experience: data.min_experience,
          status: "Open",
          candidates_count: 0
        };
        setActiveJob(newJobObj);
        await fetchJobsList();
        setStage("job-created");
        showNotification(`Job Opening ${data.job_code} created successfully.`, "success");
      }
    } catch (err) {
      showNotification("Failed to create job opening", "error");
    }
  };

  const handleOpenEditRoleModal = (job) => {
    setEditingJob(job);
    setEditTitle(job.title || "");
    setEditDesc(job.description || "");
    setEditReqSkills(job.required_skills || []);
    setEditPrefSkills(job.preferred_skills || []);
    setEditMinExp(job.min_experience ?? 0);
    setEditNewReqSkill("");
    setEditNewPrefSkill("");
  };

  const handleReanalyzeEditJD = async () => {
    if (!editDesc.trim()) return;
    setEditAnalyzing(true);
    try {
      const res = await apiFetch(`${API_BASE}/ai/analyze-jd`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: editTitle,
          jd_text: editDesc,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        const names = (list) => (list || []).map((x) => (typeof x === "string" ? x : x.skill || x.name)).filter(Boolean);
        const found = names(data.required_skills);
        const years = data.min_experience ?? data.minimum_experience;
        // Anything the description doesn't mention stays as it was.
        if (found.length) setEditReqSkills(found);
        if (data.preferred_skills?.length) setEditPrefSkills(names(data.preferred_skills));
        if (years) setEditMinExp(years);
        showNotification(found.length ? "Requirements updated from the description." : "No known skills were found in the description.", found.length ? "success" : "info");
      }
    } catch (e) {
      showNotification("AI analysis failed", "error");
    } finally {
      setEditAnalyzing(false);
    }
  };

  const handleSaveEditRole = async () => {
    if (!editingJob) return;
    setSavingEdit(true);
    try {
      const res = await apiFetch(`${API_BASE}/job/${editingJob.id}/update`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: editTitle,
          description: editDesc,
          required_skills: editReqSkills,
          preferred_skills: editPrefSkills,
          min_experience: editMinExp,
        }),
      });
      if (res.ok) {
        showNotification("Role updated successfully.", "success");
        setEditingJob(null);
        await fetchJobsList();
        if (activeJob && activeJob.id === editingJob.id) {
          setActiveJob(prev => ({
            ...prev,
            title: editTitle,
            description: editDesc,
            required_skills: editReqSkills,
            preferred_skills: editPrefSkills,
            min_experience: editMinExp
          }));
          setJobTitle(editTitle);
          setRequiredSkills(editReqSkills);
          setMinExperience(editMinExp);
        }
      } else {
        throw new Error("Update failed");
      }
    } catch (e) {
      showNotification("Failed to update role", "error");
    } finally {
      setSavingEdit(false);
    }
  };

  const handleCopyApplicationLink = (job) => {
    const jobCode = job.job_code || job.id;
    const link = `${window.location.origin}/apply/${jobCode}`;
    if (navigator.clipboard) {
      navigator.clipboard.writeText(link);
    }
    showNotification("Candidate application link copied.", "info");
  };

  const handleViewApplications = async (job) => {
    setActiveJob(job);
    setJobTitle(job.title);
    setRequiredSkills(job.required_skills);
    setMinExperience(job.min_experience);
    // Open the page first: the server can take several seconds, and nothing
    // from the last job may stay on screen meanwhile.
    setRankingData(null);
    setSelectedCandidates([]);
    setSelectedCandidateIds(new Set());
    setStage("results");
    setActiveTab("ranking");
    await Promise.all([fetchRanking(job.id), fetchOverrides(), fetchIdentityAudit(), fetchSelections(job.id)]);
  };

  const handleResetDemoData = async () => {
    try {
      const res = await apiFetch(`${API_BASE}/reset`, { method: "POST" });
      if (!res.ok) throw new Error("Reset refused");
      setRankingData(null);
      setOverrides([]);
      setIdentityAudit({
        total_decisions: 0,
        total_agreements: 0,
        total_overrides: 0,
        total_close_calls: 0,
        total_screened_blind: 0,
        total_identities_revealed: 0,
        post_reveal_overrides: 0,
        decision_divergence_rate: 0.0
      });
      setAuditResult(null);
      setRevealedIds(new Set());
      setJobsList([]);
      setActiveJob(null);
      setStage("jobs-dashboard");
      showNotification("All data cleared.", "info");
    } catch (err) {
      showNotification("Failed to reset data", "error");
    }
  };

  const handleLoadDemoDataset = async () => {
    setLoading(true);
    try {
      const res = await apiFetch(`${API_BASE}/seed-sample?both_jobs=true`, { method: "POST" });
      if (!res.ok) throw new Error("Load refused");
      const loaded = await res.json();
      // Start from the job list: every ranking belongs to one job.
      setActiveJob(null);
      setRankingData(null);
      setLearningData(null);
      await fetchJobsList();
      await fetchOverrides();
      await fetchIdentityAudit();
      setStage("jobs-dashboard");
      showNotification(`Sample data loaded: ${loaded.candidate_count} invented candidates across 2 jobs.`, "success");
    } catch (err) {
      showNotification("Failed to load demo dataset", "error");
    } finally {
      setLoading(false);
    }
  };

  // Inspect Decision
  
  
    const fetchSystemEvaluation = async () => {
    setEvaluatingSystem(true);
    try {
      const res = await apiFetch(`${API_BASE}/ai/evaluate-system`, { method: "POST" });
      if (res.ok) {
        const data = await res.json();
        setEvaluationData(data);
      }
    } catch (e) {
      console.error("System evaluation error:", e);
    } finally {
      setEvaluatingSystem(false);
    }
  };

  const fetchLearningAnalysis = async () => {
    setLearningLoading(true);
    try {
      const res = await apiFetch(`${API_BASE}/ai/learning-analysis`, { method: "POST" });
      if (res.ok) {
        const data = await res.json();
        setLearningData(data);
      }
      const fbRes = await apiFetch(`${API_BASE}/ai/feedback`);
      if (fbRes.ok) {
        const fbData = await fbRes.json();
        setFeedbackHistory(fbData.feedback || []);
      }
    } catch (e) {
      console.error("Learning analysis error:", e);
    } finally {
      setLearningLoading(false);
    }
  };

  const handleApproveImprovement = async ({ feature, target }) => {
    try {
      const res = await apiFetch(`${API_BASE}/ai/improvements/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ feature, target }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail);
      setLearningData((prev) => ({
        ...prev,
        recurring_issues: prev.recurring_issues.map((i) =>
          i.feature === feature && i.target === target ? { ...i, approval: data.approval } : i),
      }));
      showNotification("Approval saved in the audit log.", "success");
    } catch (e) {
      showNotification(e?.message || "Could not save the approval.", "error");
    }
  };

  const handleQuickFeedback = async (feature, target, type, candId = null, comment = "", corrected = "") => {
    try {
      const res = await apiFetch(`${API_BASE}/ai/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_id: candId || inspectCandidate?.candidate_id || null,
          job_id: activeJob?.id || "job_001",
          ai_feature: feature,
          target: target,
          feedback_type: type,
          rating: type === "CORRECT" ? 5 : type === "PARTIALLY_CORRECT" ? 3 : 1,
          comment: comment,
          corrected_value: corrected
        })
      });
      if (res.ok) {
        const data = await res.json();
        if (data.is_quarantined) {
          showNotification(`Feedback Quarantined by Safety Gate: ${data.quarantine_reason}`, "error");
        } else {
          showNotification("Feedback recorded. Thank you for rating AI accuracy.", "success");
        }
        if (activeTab === "ai-learning") {
          fetchLearningAnalysis();
        }
      }
    } catch (e) {
      showNotification("Failed to submit feedback", "error");
    }
  };

  const fetchStabilityAudit = async (candidateId) => {
    setStabilityError(null);
    try {
      const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/stability-audit`);
      if (res.ok) setStabilityData(await res.json());
    } catch (e) {
      /* a previous run simply may not exist yet */
    }
  };

  const runStabilityAudit = async (candidateId) => {
    setStabilityLoading(true);
    setStabilityError(null);
    try {
      const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/stability-audit`, { method: "POST" });
      if (!res.ok) {
        let detail = `Audit failed (HTTP ${res.status})`;
        try { const b = await res.json(); if (b?.detail) detail = b.detail; } catch (e) { /* non-JSON */ }
        throw new Error(detail);
      }
      setStabilityData(await res.json());
    } catch (e) {
      setStabilityError(e?.message || "Could not run the stability audit.");
    } finally {
      setStabilityLoading(false);
    }
  };

  const handleOpenInspector = async (cand) => {
    setInspectCandidate(cand);
    setInspectorActiveTab("ai-evidence");
    setStabilityData(null);
    setStabilityError(null);
    fetchStabilityAudit(cand.candidate_id);
    setXrayActive(false);
    setXrayData(null);
    setCandidateEvidenceData(null);
    setEvidenceSources(null);
    setReanalysisResult(null);
    setReanalysisError(null);

    try {
      const res = await apiFetch(`${API_BASE}/candidate/${cand.candidate_id}/evidence`);
      if (res.ok) {
        const data = await res.json();
        setCandidateEvidenceData(data);
      }
      await fetchEvidenceSources(cand.candidate_id);
    } catch (e) {
      console.error(e);
    }

    try {
      const res = await apiFetch(`${API_BASE}/candidate/${cand.candidate_id}/timeline`);
      if (res.ok) {
        const data = await res.json();
        setCandidateTimeline(data.timeline || []);
      }
    } catch (e) {
      console.error(e);
    }
  };

  const fetchEvidenceSources = async (candidateId) => {
    const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/evidence-sources`);
    setEvidenceSources(res.ok ? await res.json() : null);
  };

  // RE-READ RESUME HANDLER
  const handleReanalyzeCandidateWithAI = async (candidateId) => {
    setReanalyzing(true);
    setReanalysisError(null);
    setReanalysisResult(null);

    try {
      const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/reanalyze`, {
        method: "POST",
      });
      if (!res.ok) {
        throw new Error(await refusal(res, "The resume could not be read again"));
      }
      const data = await res.json();
      setReanalysisResult(data);
      
      // Update displayed inspector candidate data
      setInspectCandidate(prev => ({
        ...prev,
        final_score: data.new_score,
        semantic_matches: data.semantic_matches,
        ai_confidence: data.overall_confidence,
        skills: data.new_skills,
        years_experience: data.years_experience,
      }));

      // Refresh candidate evidence
      const evRes = await apiFetch(`${API_BASE}/candidate/${candidateId}/evidence`);
      if (evRes.ok) {
        const evData = await evRes.json();
        setCandidateEvidenceData(evData);
      }
      await fetchEvidenceSources(candidateId);

      // Refresh timeline
      const timeRes = await apiFetch(`${API_BASE}/candidate/${candidateId}/timeline`);
      if (timeRes.ok) {
        const timeData = await timeRes.json();
        setCandidateTimeline(timeData.timeline || []);
      }

      // Refresh background ranking list
      fetchRanking(activeJob?.id);

      showNotification(data.message, data.has_changes ? "success" : "info");
    } catch (err) {
      setReanalysisError("The resume could not be read again. Nothing was changed.");
      showNotification("The resume could not be read again. Nothing was changed.", "error");
    } finally {
      setReanalyzing(false);
    }
  };

  const handleRunXRay = async (candidateId) => {
    setXrayLoading(true);
    setXrayActive(true);
    try {
      const res = await apiFetch(`${API_BASE}/xray/${candidateId}`);
      if (!res.ok) throw new Error("Failed to run Decision X-Ray");
      const data = await res.json();
      setXrayData(data);
    } catch (err) {
      showNotification("Failed to run Decision X-Ray: " + err.message, "error");
    } finally {
      setXrayLoading(false);
    }
  };

  const handleIssuePrivateLink = async (candidateId) => {
    if (!window.confirm("Create a new private link for this candidate? Their current link will stop working.")) return;
    try {
      const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/private-link`, { method: "POST" });
      if (!res.ok) return;
      const link = applicationLink((await res.json()).application_token);
      // Shown rather than only copied: it cannot be read again later.
      window.prompt("Send this link to the candidate only. It will not be shown again.", link);
    } catch {
      showNotification("The link was not created. Check that the server is running.", "error");
    }
  };

  const handleRevealIdentity = async (candidateId) => {
    setRevealingCandidateId(candidateId);
    try {
      const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/reveal`, { method: "POST" });
      if (res.ok) {
        const data = await res.json();
        markTour("reveal");
        setRevealedIds(prev => new Set([...prev, candidateId]));
        setRevealedIdentitiesMap(prev => ({ ...prev, [candidateId]: data }));
        
        if (inspectCandidate && inspectCandidate.candidate_id === candidateId) {
          setInspectCandidate(prev => ({
            ...prev,
            identity_revealed: true,
            name: data.name,
            email: data.email,
            phone: data.phone,
            location: data.location,
          }));
        }

        await fetchRanking(activeJob?.id);
        await fetchIdentityAudit();
        await fetchSelections(activeJob?.id);
        showNotification(`Identity revealed: ${data.name}`, "info");
      }
    } catch (err) {
      showNotification("Failed to reveal candidate identity", "error");
    } finally {
      setRevealingCandidateId(null);
    }
  };

  const testCoverage = jobsList.find((j) => j.id === activeJob?.id)?.test_coverage;

  const skillsRead = new Set((candidateExtractedData?.skills_detected || []).map((s) => s.toLowerCase()));
  const skillsNotFound = (candidateJob?.required_skills || []).filter((s) => !skillsRead.has(s.trim().toLowerCase()));

  // People with the same score share a place: the order among them means nothing.
  const ranksByScore = useMemo(() => {
    const byScore = new Map();
    for (const c of rankingData?.results || []) {
      const score = c.final_score.toFixed(6);
      byScore.set(score, [...(byScore.get(score) || []), c.rank]);
    }
    return byScore;
  }, [rankingData]);
  const isTied = (cand) => ranksByScore.get(cand.final_score.toFixed(6)).length > 1;
  const tiedRank = (cand) => Math.min(...ranksByScore.get(cand.final_score.toFixed(6)));

  // For display only. close_call_ids() in api.py decides what is recorded.
  const isCloseCall = (candidate) => {
    const ranked = rankingData?.results || [];
    if (ranked.length <= 8) return false;
    const cutoff = (ranked[7].final_score + ranked[8].final_score) / 2;
    return Math.abs(candidate.final_score - cutoff) <= 0.02 + 1e-9;
  };

  const handleOpenDecisionDialog = (candidate, defaultChoice) => {
    setDecisionModalCandidate({ ...candidate, close_call: isCloseCall(candidate) });
    setRecruiterChoice(defaultChoice);
    setOverrideReason("");
    setApplicantMessage("");
  };

  // Both ways of going against the evidence need a reason in the recruiter's own words.
  const decisionMismatch = Boolean(decisionModalCandidate?.consistency && !decisionModalCandidate.consistency.is_consistent);
  const decisionIsOverride = Boolean(decisionModalCandidate) && !decisionModalCandidate.close_call
    && recruiterChoice !== Boolean(decisionModalCandidate.ai_recommended);
  const decisionNeedsReason = decisionIsOverride || (recruiterChoice === true && decisionMismatch);
  const messageLength = applicantMessage.trim().length;
  const reasonMissing = (decisionNeedsReason && overrideReason.trim().length < MIN_REASON) || (messageLength > 0 && messageLength < MIN_REASON);

  const handleConfirmRecruiterDecision = async () => {
    if (!decisionModalCandidate) return;

    try {
      const res = await apiFetch(`${API_BASE}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_id: decisionModalCandidate.candidate_id,
          recruiter_decision: Boolean(recruiterChoice),
          reason: decisionNeedsReason ? overrideReason.trim() : "",
          applicant_message: applicantMessage.trim(),
        }),
      });
      if (res.ok) {
        const targetJob = activeJob?.id || activeJob?.job_code || "job_001";
        // Synchronize with persistent candidate_selection status in SQLite
        try {
          await apiFetch(`${API_BASE}/candidate/selection/update-status`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              job_id: targetJob,
              candidate_id: decisionModalCandidate.candidate_id,
              status: recruiterChoice ? "SELECTED" : "REJECTED",
              final_decision: recruiterChoice ? "Selected for Review" : "Declined in Review"
            })
          });
          await fetchSelections(targetJob);
          await fetchJobsList();
        } catch (selErr) {
          console.error("Failed to sync selection status:", selErr);
        }

        showNotification(
          `Decision recorded for ${decisionModalCandidate.blind_label}: ${recruiterChoice ? "Selected" : "Declined / Not Selected"}`,
          recruiterChoice ? "success" : "info"
        );
        fetchOverrides();
        fetchIdentityAudit();
        setDecisionModalCandidate(null);
        markTour("override");
      } else {
        showNotification(await refusal(res, "The decision was not recorded"), "error");
      }
    } catch (err) {
      showNotification("Failed to log recruiter action", "error");
    }
  };

  const goToTourStep = async (step) => {
    if (step === "decide") {
      const job = activeJob || jobsList[0];
      if (!job) return showNotification("There is no job to open yet.", "error");
      if (stage !== "results") await handleViewApplications(job);
      return setActiveTab("decide-first");
    }
    setStage("results");
    if (step === "log") {
      setActiveTab("governance");
      return markTour("log");
    }
    setActiveTab("ranking");
    const top = rankingData?.results?.[0];
    if (!top) return showNotification("This job has no applicants yet.", "error");
    if (step === "override") return handleOpenDecisionDialog(top, false);
    // Another visitor may have revealed this person already.
    if (top.identity_revealed || revealedIds.has(top.candidate_id)) markTour("reveal");
    return handleOpenInspector(top);
  };

  const runAudit = async () => {
    setAuditLoading(true);
    try {
      const res = await apiFetch(`${API_BASE}/override-audit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          proxy_group_a: auditGroupA,
          proxy_group_b: auditGroupB,
        }),
      });
      if (!res.ok) {
        const errJson = await res.json();
        throw new Error(errJson.detail || "Audit execution failed");
      }
      const data = await res.json();
      setAuditResult(data);
    } catch (err) {
      showNotification(err.message, "error");
      setAuditResult(null);
    } finally {
      setAuditLoading(false);
    }
  };

  // Shared by the HR console and the candidate pages.
  const toast = statusMessage && (
    <div role="status" className="fixed bottom-28 right-4 sm:right-8 max-w-[calc(100vw-2rem)] z-50">
      <div className={`px-4 py-2.5 rounded-lg text-xs font-medium border flex items-center gap-2 ${
        statusMessage.type === "error"
          ? "bg-bad-tint text-bad border-bad-line"
          : statusMessage.type === "info"
          ? "bg-tint text-accent border-line"
          : "bg-good-tint text-good border-good-line"
      }`}>
        {statusMessage.type === "error" ? <AlertTriangle className="w-4 h-4 text-bad" /> : <CheckCircle2 className="w-4 h-4 text-good" />}
        <span>{statusMessage.text}</span>
      </div>
    </div>
  );

  // =========================================================================
  // VIEW RENDER: CANDIDATE STANDALONE PORTAL ROUTE (/apply/:jobId)
  // =========================================================================
  if (isCandidateRoute) {
    return (
      <div className="workspace min-h-screen bg-page text-ink flex flex-col font-sans selection:bg-solid selection:text-on-solid">
        <header className="border-b border-line px-4 sm:px-8 py-4 flex items-center gap-5">
          <span className="display text-xl">GlassBox</span>
          <span className="text-sm text-mute">Candidate application</span>
        </header>

        <main className="flex-1 max-w-3xl w-full mx-auto px-4 sm:px-8 py-8 flex flex-col gap-6">
          {!session.ready || candidateUnreachable ? (
            <div className="p-6 sm:p-10 bg-panel border border-line rounded-xl">
              <WakingServer
                failed={session.failed || candidateUnreachable}
                onRetry={() => (session.ready ? fetchCandidateJobDetails(candidateJobIdParam) : session.tryAgain())}
              />
            </div>
          ) : candidateJobLoading || (!candidateJob && !candidateJobNotFound) ? (
            <p role="status" className="p-12 text-center text-sm text-mute bg-panel border border-line rounded-xl">Loading the job</p>
          ) : candidateJobNotFound ? (
            <div className="p-12 text-center bg-panel border border-line rounded-xl space-y-3">
              <AlertTriangle className="w-8 h-8 text-warn mx-auto" />
              <h3 className="text-base font-semibold text-ink">{candidateLinkInvalid ? "This link does not work" : "Job Opening Not Found"}</h3>
              <p className="text-xs text-mute max-w-sm mx-auto">
                {candidateLinkInvalid
                  ? "Check that you copied the whole link. If it was replaced, ask the hiring team for a new one."
                  : "Job opening not found or no longer available. Please check the application link and try again."}
              </p>
            </div>
          ) : candidateStage === "submitted" ? (
            <div className="bg-panel border border-line rounded-xl p-10 text-center space-y-4">
              <div className="w-12 h-12 rounded-full bg-good-tint border border-good-line flex items-center justify-center mx-auto text-good">
                <Check className="w-6 h-6" />
              </div>
              <h3 className="text-xl font-semibold text-ink">Application sent</h3>
              <p className="text-xs text-mute max-w-md mx-auto leading-relaxed">
                Thank you for applying for <strong>{candidateJob?.title}</strong>. A recruiter will read your resume and answers without seeing who you are.
              </p>
              {applicationToken() && <PrivateLink token={applicationToken()} />}
              {currentCandidateId && <CandidateExplanation candidateId={currentCandidateId} />}
            </div>
          ) : (
            <div className="bg-panel border border-line rounded-xl p-6 flex flex-col gap-6">
              <div className="border-b border-line pb-5">
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-xs tabular-nums px-2 py-0.5 rounded bg-tint text-accent border border-line font-semibold">
                    {candidateJob?.job_code || "GH-2026-001"}
                  </span>
                  <span className="text-xs text-mute">CloudScale AI</span>
                </div>
                <h1 className="text-2xl display text-ink">{candidateJob?.title}</h1>
                <p className="text-xs text-mute mt-2 whitespace-pre-line leading-relaxed">
                  {candidateJob?.description}
                </p>

                <div className="mt-4 pt-3 border-t border-line">
                  <span className="text-xs font-semibold uppercase tracking-wider text-mute block mb-2">
                    Role Requirements
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {candidateJob?.required_skills?.map((s) => (
                      <span key={s} className="text-xs px-2.5 py-1 rounded bg-raised text-soft border border-line font-medium">
                        {s}
                      </span>
                    ))}
                  </div>
                </div>
              </div>

              {candidateStage === "apply-form" && (
                <div className="flex flex-col gap-5">
                  <h2 className="text-base font-semibold text-ink">Apply for this role</h2>
                  {session.demo && (
                    <p className="text-sm text-warn bg-warn-tint border border-warn-line rounded-lg px-3 py-2">
                      This is a public demo. Other visitors can see what you submit, so use invented details, not your own.
                    </p>
                  )}

                  {candidateJob?.score_weights && <HowYouAreJudged weights={candidateJob.score_weights} />}

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                    <div>
                      <label htmlFor="field-full-name" className="block text-xs font-medium text-ink mb-1">Full Name *</label>
                      <input id="field-full-name"
                        type="text"
                        required
                        value={candidateName}
                        onChange={(e) => setCandidateName(e.target.value)}
                        placeholder="e.g. Alex Rivera"
                        className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                      />
                    </div>
                    <div>
                      <label htmlFor="field-email-address" className="block text-xs font-medium text-ink mb-1">Email Address *</label>
                      <input id="field-email-address"
                        type="email"
                        required
                        value={candidateEmail}
                        onChange={(e) => setCandidateEmail(e.target.value)}
                        placeholder="e.g. alex.rivera@example.com"
                        className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                      />
                    </div>
                    <div>
                      <label htmlFor="field-phone-number-optional" className="block text-xs font-medium text-ink mb-1">Phone Number (Optional)</label>
                      <input id="field-phone-number-optional"
                        type="tel"
                        value={candidatePhone}
                        onChange={(e) => setCandidatePhone(e.target.value)}
                        placeholder="+1 (555) 012-3456"
                        className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                      />
                    </div>
                    <div>
                      <label htmlFor="field-location" className="block text-xs font-medium text-ink mb-1">Location</label>
                      <input id="field-location"
                        type="text"
                        value={candidateLocation}
                        onChange={(e) => setCandidateLocation(e.target.value)}
                        placeholder="City, State"
                        className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                      />
                    </div>
                  </div>


                  {/* Reservation & Accommodation: optional, confidential, and kept
                      out of the merit pipeline entirely (separate endpoint + table). */}
                  <details className="border border-line rounded-xl p-4 bg-well [&[open]>*+*]:mt-3">
                    <summary className="cursor-pointer text-sm font-bold text-ink">
                      Reservation or accommodation (optional)
                    </summary>
                    <p className="text-xs text-mute leading-relaxed">
                      Confidential. It is kept apart from your application and is not used to
                      calculate your screening score.
                    </p>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label htmlFor="field-community-category" className="block text-xs font-medium text-ink mb-1">Community Category</label>
                        <select id="field-community-category"
                          value={protCommunity}
                          onChange={(e) => setProtCommunity(e.target.value)}
                          className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                        >
                          <option value="">Select (optional)</option>
                          <option value="BC">BC</option>
                          <option value="BCM">BCM</option>
                          <option value="MBC_DNC">MBC / DNC</option>
                          <option value="SC">SC</option>
                          <option value="ST">ST</option>
                          <option value="Other">Other</option>
                          <option value="Prefer not to disclose">Prefer not to disclose</option>
                        </select>
                      </div>
                      <div>
                        <label htmlFor="field-community-certificate-reference" className="block text-xs font-medium text-ink mb-1">Community Certificate Reference</label>
                        <input id="field-community-certificate-reference"
                          type="text"
                          value={protCommunityRef}
                          onChange={(e) => setProtCommunityRef(e.target.value)}
                          placeholder="Certificate number / reference"
                          className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                        />
                      </div>
                      <div>
                        <label htmlFor="field-disability-status" className="block text-xs font-medium text-ink mb-1">Disability Status</label>
                        <select id="field-disability-status"
                          value={protDisabilityStatus}
                          onChange={(e) => setProtDisabilityStatus(e.target.value)}
                          className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                        >
                          <option value="">Select (optional)</option>
                          <option value="Yes">Yes</option>
                          <option value="No">No</option>
                          <option value="Prefer not to disclose">Prefer not to disclose</option>
                        </select>
                      </div>
                      <div>
                        <label htmlFor="field-disability-category" className="block text-xs font-medium text-ink mb-1">Disability Category</label>
                        <input id="field-disability-category"
                          type="text"
                          value={protDisabilityCategory}
                          onChange={(e) => setProtDisabilityCategory(e.target.value)}
                          placeholder="e.g. Locomotor"
                          className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                        />
                      </div>
                      <div>
                        <label htmlFor="field-disability-percentage" className="block text-xs font-medium text-ink mb-1">Disability Percentage</label>
                        <input id="field-disability-percentage"
                          type="number"
                          min="0"
                          max="100"
                          value={protDisabilityPct}
                          onChange={(e) => setProtDisabilityPct(e.target.value)}
                          placeholder="0 - 100"
                          className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                        />
                      </div>
                      <div>
                        <label htmlFor="field-udid-certificate-reference" className="block text-xs font-medium text-ink mb-1">UDID Certificate Reference</label>
                        <input id="field-udid-certificate-reference"
                          type="text"
                          value={protUdidRef}
                          onChange={(e) => setProtUdidRef(e.target.value)}
                          placeholder="UDID number / reference"
                          className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                        />
                      </div>
                    </div>

                    <div>
                      <label htmlFor="field-accommodation-request" className="block text-xs font-medium text-ink mb-1">Accommodation Request</label>
                      <textarea id="field-accommodation-request"
                        rows={2}
                        value={protAccommodation}
                        onChange={(e) => setProtAccommodation(e.target.value)}
                        placeholder="e.g. Screen reader compatible materials"
                        className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                      />
                    </div>

                    <label className="flex items-start gap-2 text-xs text-soft">
                      <input
                        type="checkbox"
                        checked={protConsent}
                        onChange={(e) => setProtConsent(e.target.checked)}
                        className="mt-0.5"
                      />
                      <span>
                        I consent to GlassBox storing this information for reservation and accommodation
                        purposes only. It is never shared with the screening AI and never affects my score.
                      </span>
                    </label>
                  </details>

                  <div>
                    <p className="text-xs font-semibold text-ink mb-1">Upload Resume</p>
                    <div
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => { e.preventDefault(); chooseResume(e.dataTransfer.files?.[0]); }}
                      className="border border-dashed border-line bg-well hover:bg-hover rounded-xl p-6 text-center flex flex-col items-center justify-center gap-2 transition">
                      <FileText className="w-8 h-8 text-mute" />
                      <div className="text-xs text-ink font-medium">
                        Drag &amp; drop your resume or
                      </div>
                      <label className="cursor-pointer focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-white px-4 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-ink border border-line transition">
                        Browse Files
                        <input
                          type="file"
                          accept=".pdf,.docx"
                          onChange={(e) => chooseResume(e.target.files?.[0])}
                          aria-label="Upload your resume, PDF or Word"
                          className="sr-only"
                        />
                      </label>
                      <div className="text-xs text-mute">PDF or Word (.docx) &bull; Max 4 MB</div>
                    </div>

                    {candidateResumeFile && (
                      <div className="mt-3 p-3 rounded-lg bg-good-tint border border-good-line text-xs text-good flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-good" />
                          <span className="font-semibold">{candidateResumeFile.name}</span>
                        </div>
                        <span className="text-xs font-medium text-good">Ready</span>
                      </div>
                    )}

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                      <div className="flex flex-col items-start gap-1 text-left">
                        <button type="button" onClick={handleLoadSampleCandidatePDF} className="text-xs text-accent hover:underline">
                          Use a sample resume
                        </button>
                        <button type="button" onClick={handleLoadHiddenTextSample} className="text-xs text-accent hover:underline">
                          Try one with hidden keywords
                        </button>
                      </div>

                      <button
                        onClick={handleCandidateResumeAnalyze}
                        disabled={candidateUploading || !candidateResumeFile || !!candidateExtractedData}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                      >
                        <Activity className={`w-3.5 h-3.5 ${candidateUploading ? 'animate-spin' : ''}`} />
                        <span>{candidateUploading ? "Reading..." : applicationToken() ? "Replace my resume" : "Send and check my resume"}</span>
                      </button>
                    </div>
                  </div>

                  {candidateExtractedData?.parsing_integrity?.status === "LOW_CONFIDENCE" && (
                    <div className="p-4 rounded-xl bg-warn-tint border border-warn-line text-xs space-y-2">
                      <div className="flex items-start gap-2">
                        <AlertTriangle className="w-4 h-4 text-warn mt-0.5 shrink-0" />
                        <div className="space-y-1.5">
                          <strong className="block text-warn">
                            Please check what we read from your resume
                          </strong>
                          <p className="text-soft leading-relaxed">
                            The skills and experience below may be incomplete. If something is missing,
                            upload a file with selectable text, not a scan or photo.
                          </p>
                          <ul className="list-disc list-inside text-warn space-y-0.5">
                            {candidateExtractedData.parsing_integrity.reasons?.map((r, i) => (
                              <li key={i}>{r}</li>
                            ))}
                          </ul>
                          <p className="text-xs text-mute italic">
                            Your application was still received. To correct it, choose another file above.
                          </p>
                        </div>
                      </div>
                    </div>
                  )}

                  {candidateExtractedData && (
                    <div className="p-4 rounded-xl bg-well border border-line space-y-3 text-xs">
                      <div className="font-semibold text-ink flex items-center gap-1.5">
                        {candidateExtractedData.parsing_integrity?.status === "LOW_CONFIDENCE" ? (
                          <AlertTriangle className="w-4 h-4 text-warn" />
                        ) : (
                          <CheckCheck className="w-4 h-4 text-good" />
                        )}
                        <span>What we read from your resume</span>
                        <ParsingIntegrityBadge
                          status={candidateExtractedData.parsing_integrity?.status}
                          reasons={candidateExtractedData.parsing_integrity?.reasons}
                        />
                      </div>

                      <div className="grid sm:grid-cols-2 gap-3 text-xs">
                        <div>
                          <span className="text-mute block mb-1">Detected Skills:</span>
                          <div className="flex flex-wrap gap-1">
                            {candidateExtractedData.skills_detected?.map(s => (
                              <span key={s} className="px-2 py-0.5 rounded bg-panel text-soft border border-line text-xs">
                                {s}
                              </span>
                            ))}
                          </div>
                        </div>
                        <div>
                          <span className="text-mute block mb-1">Experience:</span>
                          <span className="font-semibold text-ink">{candidateExtractedData.years_experience} years</span>
                        </div>
                      </div>

                      {skillsNotFound.length > 0 && (
                        <div className="border-l-2 border-warn pl-3 text-sm text-soft">
                          <p className="font-semibold text-ink">Not found in your resume: {skillsNotFound.join(", ")}</p>
                          <p className="mt-1">
                            This role asks for {skillsNotFound.length === 1 ? "it" : "them"}. If you do have {skillsNotFound.length === 1 ? "this skill" : "any of these"},
                            say where you used it in your resume, then press &ldquo;Replace my resume&rdquo;. A person will read what you write, so only add what is true.
                          </p>
                        </div>
                      )}

                      <div className="pt-3 border-t border-line flex justify-end">
                        <button
                          onClick={() => setCandidateStage("assessment")}
                          className="inline-flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold bg-solid hover:bg-solid-hover text-on-solid transition"
                        >
                          <span>Continue to Role Questions</span>
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {candidateStage === "assessment" && (
                <div className="flex flex-col gap-5">
                  <div className="bg-tint p-3.5 rounded-lg border border-line text-xs text-accent">
                    <span className="font-semibold">Role-Specific Questions:</span>
                    <span className="ml-1">Answer these practical scenarios relevant to {candidateJob?.title}.</span>
                  </div>

                  <div className="space-y-4">
                    {candidateAssessmentQuestions.map((q, idx) => (
                      <div key={q.question_id || idx} className="p-4 rounded-xl bg-panel border border-line space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold text-ink">
                            Question {idx + 1} &bull; <span className="text-accent">{q.skill}</span>
                          </span>
                        </div>

                        <p className="text-xs text-soft leading-relaxed font-medium">
                          {q.question}
                        </p>

                        <div className="space-y-1.5 pt-1">
                          {q.options?.map((opt, optIdx) => (
                            <label
                              key={optIdx}
                              onClick={() => handleSelectCandidateAnswer(q.question_id, optIdx)}
                              className={`flex items-start gap-2.5 p-2.5 rounded-lg border text-xs cursor-pointer transition ${
                                candidateAnswers[q.question_id] === optIdx
                                  ? "bg-tint border-accent text-accent font-medium"
                                  : "bg-panel border-line text-soft hover:bg-hover"
                              }`}
                            >
                              <input
                                type="radio"
                                name={`q_${q.question_id}`}
                                checked={candidateAnswers[q.question_id] === optIdx}
                                onChange={() => {}}
                                className="mt-0.5 accent-accent"
                              />
                              <span>{opt}</span>
                            </label>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="pt-4 border-t border-line flex items-center justify-between">
                    <button
                      onClick={() => setCandidateStage("apply-form")}
                      className="px-4 py-2 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-soft border border-line"
                    >
                      Back
                    </button>

                    <button
                      onClick={handleSubmitCandidateAssessment}
                      disabled={submittingAssessment}
                      className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                    >
                      <span>{submittingAssessment ? "Submitting..." : "Submit Application"}</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
          {applicationToken() && currentCandidateId && !candidateJobLoading && <EraseApplication />}
        </main>
        {toast}
      </div>
    );
  }

  // =========================================================================
  // VIEW RENDER 1: PUBLIC LANDING PAGE (ROOT ROUTE /)
  // =========================================================================
  if (isLandingRoute) {
    return <LandingPage onNavigate={navigate} />;
  }

  if (!session.ready) {
    return (
      <main className="workspace min-h-screen bg-page text-ink flex flex-col justify-center gap-8 p-6 sm:p-12 font-sans">
        <h1 className="display text-xl">GlassBox</h1>
        <WakingServer failed={session.failed} onRetry={session.tryAgain} />
        <button onClick={() => navigate("/")} className="self-start text-sm text-accent hover:underline">Back to the landing page</button>
      </main>
    );
  }
  if (session.locked) return <SignInPage demo={session.demo} onHome={() => navigate("/")} />;

  // =========================================================================
  // VIEW RENDER 2: HR / RECRUITER WORKSPACE (/hr)
  // =========================================================================
  return (
    <div className="workspace min-h-screen bg-page text-ink flex flex-col font-sans selection:bg-solid selection:text-on-solid">
      <header className="border-b border-line bg-page sticky top-0 z-40 px-4 sm:px-8 py-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div className="flex items-center gap-5">
          <button onClick={() => navigate("/")} className="display text-xl" title="Back to the landing page">GlassBox</button>
          <span className="hidden sm:inline text-sm text-mute">HR workspace</span>
        </div>

        {/* Global Controls */}
        <div className="flex flex-wrap items-center gap-2">
          <AccountMenu user={session.user} demo={session.demo} notify={showNotification} />

          {session.can("admin") && session.canClear && (<button
            onClick={handleLoadDemoDataset}
            disabled={loading}
            className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-ink border border-line transition disabled:opacity-50"
          >
            <Activity className="w-3.5 h-3.5 text-accent" />
            <span>Load Demo</span>
          </button>)}

          {session.can("admin") && session.canClear && (<button
            onClick={handleResetDemoData}
            className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-mute hover:text-bad border border-line transition"
            title="Clear all data"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Reset</span>
          </button>)}

          {session.can("hire") && stage !== "jobs-dashboard" && (<button
            onClick={handleStartNewJobOpening}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New<span className="sr-only sm:not-sr-only"> Job Opening</span></span>
          </button>)}
        </div>
      </header>

      {stage !== "jobs-dashboard" && (
        <div className="px-4 sm:px-8 pt-6 max-w-[1520px] w-full mx-auto">
          <button onClick={() => setStage("jobs-dashboard")} className="inline-flex items-center gap-1.5 text-sm font-medium hover:text-accent">
            <ArrowLeft className="w-4 h-4" aria-hidden="true" /> All jobs
          </button>
        </div>
      )}

      {toast}

      {/* Main Content Area */}
      <main className="flex-1 max-w-[1520px] w-full mx-auto px-4 sm:px-8 py-8 flex flex-col gap-6">
        {/* SCREEN 1: JOB OPENINGS DASHBOARD */}
        {stage === "jobs-dashboard" && (
          <div className="flex flex-col gap-6">
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
              <div>
                <h1 className="text-3xl sm:text-4xl display">Job openings</h1>
                <p className="text-base text-mute mt-2">Set the criteria first, then rank candidates without seeing who they are.</p>
              </div>

              {session.can("hire") && (<button
                onClick={handleStartNewJobOpening}
                className="shrink-0 whitespace-nowrap inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold bg-solid hover:bg-solid-hover text-on-solid transition"
              >
                <Plus className="w-4 h-4" />
                <span>New Job Opening</span>
              </button>)}
            </div>

            {/* Jobs Grid */}
            <div className="space-y-3">

              {jobsList.length === 0 ? (
                <div className="p-12 rounded-2xl bg-panel border border-line text-center space-y-4">
                  <div className="w-14 h-14 rounded-2xl bg-tint border border-line text-accent flex items-center justify-center mx-auto">
                    <Briefcase className="w-7 h-7" />
                  </div>
                  <div>
                    <div className="text-xl font-bold text-ink">No Active Job Openings Loaded</div>
                    <p className="text-sm text-mute max-w-md mx-auto mt-1">
                      Load the controlled demonstration dataset to inspect 20 blind-screened candidates, Decision X-Ray, and Override Auditor.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
                    {session.can("admin") && session.canClear && (<button
                      onClick={handleLoadDemoDataset}
                      disabled={loading}
                      className="inline-flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                    >
                      <Activity className="w-4 h-4" />
                      <span>{loading ? "Loading Demo..." : "Load Controlled Demo (20 Candidates)"}</span>
                    </button>)}
                    {session.can("hire") && (<button
                      onClick={handleStartNewJobOpening}
                      className="inline-flex items-center gap-2 px-5 py-3 rounded-xl text-sm font-medium bg-panel hover:bg-hover text-soft border border-line transition"
                    >
                      <Plus className="w-4 h-4" />
                      <span>Create New Role</span>
                    </button>)}
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                  {jobsList.map((job) => (
                    <div key={job.id} className="bg-panel border border-line rounded-xl p-5 flex flex-col justify-between gap-4 hover:border-line-strong transition">
                      <div>
                        <div className="flex items-center justify-between gap-2 mb-2">
                          <span className="text-xs tabular-nums px-2 py-0.5 rounded bg-tint text-accent border border-line font-semibold">
                            {job.job_code}
                          </span>
                          <span className="text-xs px-2 py-0.5 rounded font-medium bg-good-tint text-good border border-good-line">
                            {job.status}
                          </span>
                        </div>

                        <h4 className="text-base font-semibold text-ink">{job.title}</h4>
                        <p className="text-xs text-mute mt-1 line-clamp-2">{job.description}</p>

                        <div className="mt-3 pt-3 border-t border-line">
                          <span className="text-xs uppercase tracking-wider text-mute block mb-1 font-medium">REQUIREMENTS:</span>
                          <div className="flex flex-wrap gap-1">
                            {job.required_skills?.slice(0, 4).map((s) => (
                              <span key={s} className="text-xs px-2 py-0.5 rounded bg-raised text-soft border border-line">
                                {s}
                              </span>
                            ))}
                            {job.required_skills?.length > 4 && (
                              <span className="text-xs text-mute self-center">+{job.required_skills.length - 4}</span>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="pt-3 border-t border-line flex flex-col gap-2.5">
                        <div className="grid grid-cols-3 gap-2 p-2 rounded-lg bg-well border border-line tabular-nums text-center text-xs">
                          <div>
                            <span className="text-xs text-mute block uppercase">Apps</span>
                            <strong className="text-xs text-ink">{job.candidates_count ?? "\u2014"}</strong>
                          </div>
                          <div>
                            <span className="text-xs text-mute block uppercase">Screened</span>
                            <strong className="text-xs text-ink">{job.screened_count ?? "\u2014"}</strong>
                          </div>
                          <div>
                            <span className="text-xs text-mute block uppercase">Selected</span>
                            <strong className="text-xs text-accent">{job.selected_count || 0}</strong>
                          </div>
                          <div>
                            <span className="text-xs text-mute block uppercase">Revealed</span>
                            <strong className="text-xs text-accent">{job.revealed_count || 0}</strong>
                          </div>
                          <div>
                            <span className="text-xs text-mute block uppercase">Interview</span>
                            <strong className="text-xs text-good">{job.final_interview_count || 0}</strong>
                          </div>
                          <div>
                            <span className="text-xs text-mute block uppercase">Rejected</span>
                            <strong className="text-xs text-bad">{job.rejected_count || 0}</strong>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          {session.can("hire") && (<button
                            onClick={() => handleOpenEditRoleModal(job)}
                            className="px-2.5 py-1 rounded-md text-xs font-medium bg-panel hover:bg-hover text-soft border border-line transition inline-flex items-center gap-1"
                          >
                            <Edit3 className="w-3 h-3" />
                            <span>Edit Role</span>
                          </button>)}
                          
                          <button
                            onClick={() => handleCopyApplicationLink(job)}
                            className="px-2.5 py-1 rounded-md text-xs font-medium bg-panel hover:bg-hover text-accent border border-line transition inline-flex items-center gap-1"
                          >
                            <Copy className="w-3 h-3" />
                            <span>Copy Link</span>
                          </button>

                          <button
                            onClick={() => handleViewApplications(job)}
                            className="ml-auto inline-flex items-center gap-1 px-3 py-1 rounded-md text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition"
                          >
                            <span>View &rarr;</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* SCREEN 2: STEP 1 — CREATE JOB OPENING */}
        {stage === "create-job-step1" && (
          <div className="max-w-3xl w-full mx-auto flex flex-col gap-6">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div>
                <span className="text-xs uppercase tracking-wider text-accent font-semibold">Step 1 of 2</span>
                <h2 className="text-xl display text-ink">Create Job Opening</h2>
              </div>
              <button
                onClick={() => setStage("jobs-dashboard")}
                className="text-xs text-mute hover:text-ink"
              >
                Cancel
              </button>
            </div>

            <div className="bg-panel border border-line rounded-xl p-6 flex flex-col gap-4">
              <div>
                <label htmlFor="field-job-title" className="block text-xs font-medium text-ink mb-1">Job Title</label>
                <input id="field-job-title"
                  type="text"
                  value={jobTitle}
                  onChange={(e) => setJobTitle(e.target.value)}
                  placeholder="e.g. Senior Full-Stack Engineer"
                  className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                />
              </div>

              <div>
                <label htmlFor="field-job-description" className="block text-xs font-medium text-ink mb-1">Job Description</label>
                <textarea id="field-job-description"
                  rows={8}
                  value={jobDescriptionText}
                  onChange={(e) => setJobDescriptionText(e.target.value)}
                  placeholder="Paste job description text with role requirements..."
                  className="w-full bg-panel border border-line rounded-lg p-3 text-xs text-ink tabular-nums leading-relaxed focus:outline-none focus:border-accent"
                />
              </div>

              <div className="pt-3 border-t border-line flex items-center justify-between">
                <button
                  onClick={() => setStage("jobs-dashboard")}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-soft border border-line"
                >
                  Back to Dashboard
                </button>

                <button
                  onClick={handleExtractJobRequirements}
                  disabled={jdAnalyzing}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                >
                  <Activity className={`w-3.5 h-3.5 ${jdAnalyzing ? 'animate-spin' : ''}`} />
                  <span>{jdAnalyzing ? "Extracting..." : "Extract Role Requirements"}</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>
        )}

        {/* SCREEN 3: STEP 2 — ROLE REQUIREMENTS REVIEW */}
        {stage === "create-job-step2" && (
          <div className="max-w-4xl w-full mx-auto flex flex-col gap-6">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div>
                <span className="text-xs uppercase tracking-wider text-accent font-semibold">Step 2 of 2</span>
                <h2 className="text-xl display text-ink">Confirm Role Criteria &bull; {jobTitle}</h2>
              </div>
              <button
                onClick={() => setStage("create-job-step1")}
                className="text-xs text-mute hover:text-ink"
              >
                Edit Description
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div className="bg-panel border border-line rounded-xl p-5 flex flex-col gap-4">
                <div>
                  <label className="block text-xs font-semibold text-ink uppercase tracking-wider mb-2">
                    Required Skills ({requiredSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1.5 p-3 bg-well border border-line rounded-lg min-h-[90px]">
                    {requiredSkills.map((s) => (
                      <span
                        key={s}
                        className="text-xs px-2.5 py-1 rounded-md bg-panel text-soft border border-line flex items-center gap-1.5 font-medium"
                      >
                        <span>{s}</span>
                        <button aria-label={`Remove ${s}`} onClick={() => setRequiredSkills(prev => prev.filter(x => x !== s))} className="text-mute hover:text-bad">
                          <X className="w-3 h-3" />
                        </button>
                      </span>
                    ))}
                  </div>

                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      aria-label="Add a required skill"
                      value={newSkillInput}
                      onChange={(e) => setNewSkillInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && newSkillInput.trim()) {
                          setRequiredSkills(prev => [...prev, newSkillInput.trim()]);
                          setNewSkillInput("");
                        }
                      }}
                      placeholder="Add required skill..."
                      className="flex-1 bg-panel border border-line rounded-lg px-3 py-1.5 text-xs text-ink focus:outline-none focus:border-accent"
                    />
                    <button
                      onClick={() => {
                        if (newSkillInput.trim()) {
                          setRequiredSkills(prev => [...prev, newSkillInput.trim()]);
                          setNewSkillInput("");
                        }
                      }}
                      className="px-3 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-ink border border-line"
                    >
                      Add
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-ink uppercase tracking-wider mb-1">
                    Minimum Experience
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      step="0.5"
                      min="0"
                      aria-label="Minimum experience in years"
                      value={minExperience}
                      onChange={(e) => setMinExperience(parseFloat(e.target.value) || 0)}
                      className="w-24 bg-panel border border-line rounded-lg px-3 py-1.5 text-xs text-ink tabular-nums font-bold"
                    />
                    <span className="text-xs text-mute">years</span>
                  </div>
                </div>
              </div>

              <div className="bg-panel border border-line rounded-xl p-5 flex flex-col gap-4">
                <div>
                  <label className="block text-xs font-semibold text-ink uppercase tracking-wider mb-2">
                    Preferred Skills ({preferredSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1.5 p-3 bg-well border border-line rounded-lg min-h-[90px]">
                    {preferredSkills.map((s) => (
                      <span
                        key={s}
                        className="text-xs px-2.5 py-1 rounded-md bg-panel text-accent border border-line flex items-center gap-1.5 font-medium"
                      >
                        <span>{s}</span>
                        <button aria-label={`Remove ${s}`} onClick={() => setPreferredSkills(prev => prev.filter(x => x !== s))} className="text-mute hover:text-bad">
                          <X className="w-3 h-3" />
                        </button>
                      </span>
                    ))}
                  </div>

                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      aria-label="Add a preferred skill"
                      value={newPreferredSkillInput}
                      onChange={(e) => setNewPreferredSkillInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && newPreferredSkillInput.trim()) {
                          setPreferredSkills(prev => [...prev, newPreferredSkillInput.trim()]);
                          setNewPreferredSkillInput("");
                        }
                      }}
                      placeholder="Add preferred skill..."
                      className="flex-1 bg-panel border border-line rounded-lg px-3 py-1.5 text-xs text-ink focus:outline-none focus:border-accent"
                    />
                    <button
                      onClick={() => {
                        if (newPreferredSkillInput.trim()) {
                          setPreferredSkills(prev => [...prev, newPreferredSkillInput.trim()]);
                          setNewPreferredSkillInput("");
                        }
                      }}
                      className="px-3 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-ink border border-line"
                    >
                      Add
                    </button>
                  </div>
                </div>

                <div className="p-3 rounded-lg bg-tint border border-line text-xs text-accent">
                  <span className="font-semibold">Locked Criteria Weights:</span>
                  <div className="tabular-nums text-xs mt-1">
                    50% Resume Evidence &bull; 30% Role Assessment &bull; 20% Experience
                  </div>
                </div>
              </div>
            </div>

            <div className="pt-2 flex items-center justify-between">
              <button
                onClick={() => setStage("create-job-step1")}
                className="px-4 py-2 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-soft border border-line"
              >
                Back
              </button>

              <button
                onClick={handleConfirmJobCreation}
                className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition"
              >
                <Check className="w-3.5 h-3.5" />
                <span>Review &amp; Confirm Requirements</span>
              </button>
            </div>
          </div>
        )}

        {/* SCREEN 4: STEP 3 — JOB CREATED SUCCESS */}
        {stage === "job-created" && (
          <div className="max-w-2xl w-full mx-auto bg-panel border border-line rounded-xl p-8 text-center space-y-4">
            <div className="w-12 h-12 rounded-full bg-good-tint border border-good-line flex items-center justify-center mx-auto text-good">
              <Check className="w-6 h-6" />
            </div>
            <div>
              <h3 className="text-lg font-semibold text-ink">Job Opening Created</h3>
              <p className="text-xs text-mute mt-1">
                <strong>{activeJob?.job_code} &bull; {activeJob?.title}</strong> is now open.
              </p>
            </div>

            <div className="p-3.5 rounded-lg bg-well border border-line flex items-center justify-between text-xs max-w-md mx-auto">
              <span className="text-soft tabular-nums truncate">{window.location.origin}/apply/{activeJob?.job_code}</span>
              <button
                onClick={() => handleCopyApplicationLink(activeJob)}
                className="px-3 py-1 rounded-md text-xs font-medium bg-panel hover:bg-hover text-accent border border-line shrink-0 ml-2"
              >
                Copy Link
              </button>
            </div>

            <div className="pt-2 flex items-center justify-center gap-3">
              <button
                onClick={() => setStage("jobs-dashboard")}
                className="px-4 py-2 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-soft border border-line"
              >
                Back to Dashboard
              </button>
              <button
                onClick={() => handleViewApplications(activeJob)}
                className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition"
              >
                <span>Go to Screening Dashboard</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}

        {/* SCREEN 5: RESULTS & SCREENING DASHBOARD */}
        {stage === "results" && (
          <div className="flex flex-col gap-6">
            <div className="flex flex-col gap-4">
                <select
                  value={activeJob?.job_code || "GH-2026-001"}
                  onChange={(e) => handleViewApplications(jobsList.find((j) => j.job_code === e.target.value) || jobsList[0])}
                  aria-label="Job opening"
                  className="display min-w-0 max-w-full text-xl sm:text-3xl bg-page border-b border-line-strong hover:border-ink py-2 pr-2 cursor-pointer"
                >
                  {jobsList.map((j) => (
                    <option key={j.id || j.job_code} value={j.job_code}>
                      {j.title} ({j.job_code})
                    </option>
                  ))}
                </select>
              <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-soft">
                {[
                  ["Resume evidence", formatWeight(criteria?.weight_resume, 0.5), "bg-solid"],
                  ["Assessment", formatWeight(criteria?.weight_assessment, 0.3), "bg-accent"],
                  ["Experience", formatWeight(criteria?.weight_experience, 0.2), "bg-accent-deep"],
                ].map(([name, weight, colour]) => (
                  <span key={name} className="inline-flex items-center gap-2">
                    <span className={`w-3 h-3 ${colour}`} aria-hidden="true" /> {name} <strong className="text-ink">{weight}</strong>
                  </span>
                ))}
                {criteria && criteria.is_locked === false ? (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-warn">
                    <Shield className="w-4 h-4" aria-hidden="true" /> Formula unlocked
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-good">
                    <Lock className="w-4 h-4" aria-hidden="true" /> Formula locked
                  </span>
                )}
              </div>
            </div>

            {testCoverage?.not_tested.length > 0 && (
              <details className="text-sm text-soft">
                <summary className="cursor-pointer w-fit text-warn">The test does not cover {testCoverage.not_tested.length} of this job&rsquo;s skills</summary>
                <p className="mt-2 max-w-3xl">
                  It has no questions on {testCoverage.not_tested.join(", ")}.
                  {testCoverage.asked_instead.length > 0 && ` It asks about ${testCoverage.asked_instead.join(", ")} instead, which this job doesn’t list.`}
                  {" "}The test is part of every score, so weigh it with care.
                </p>
              </details>
            )}

            <nav aria-label="Results" className="flex gap-7 overflow-x-auto border-b border-line text-sm whitespace-nowrap">
              {[
                ["ranking", rankingData ? `Ranking (${rankingData.results?.length ?? 0})` : "Ranking"],
                ...(session.can("hire") ? [["decide-first", "Decide first"]] : []),
                ["selected-candidates", `Selected (${selectedCandidateIds.size})`, () => fetchSelections(activeJob?.id)],
                ["semantic-heatmap", "Skill heatmap", () => fetchSemanticHeatmap(activeJob?.id)],
                ["auditor", "Override auditor", fetchBiasFingerprint],
                ["governance", "Accountability"],
                ["ai-learning", "AI quality", () => { fetchLearningAnalysis(); fetchSystemEvaluation(); }],
              ].map(([tab, name, load]) => (
                <button key={tab} aria-current={activeTab === tab ? "true" : undefined}
                  onClick={() => { setActiveTab(tab); load?.(); }}
                  className={`shrink-0 py-3 border-b-2 transition ${
                    activeTab === tab ? "border-ink text-ink font-semibold" : "border-transparent text-mute hover:text-ink"
                  }`}>
                  {name}
                </button>
              ))}
            </nav>

            <Suspense fallback={<p className="text-sm text-mute" role="status">Loading</p>}>
            {activeTab === "decide-first" && <DecideFirst key={activeJob?.id} jobId={activeJob?.id} notify={showNotification} onDecided={() => markTour("decide")} />}
            {activeTab === "governance" && <GovernancePanel jobId={activeJob?.id} notify={showNotification} can={session.can} />}
            </Suspense>

            {activeTab === "ranking" && (
              <div className="flex flex-col gap-4">
                <div className="bg-panel border border-line rounded-xl p-4 flex flex-col gap-4">
                  <div className="flex flex-wrap items-center justify-between gap-4 text-xs">
                    <div className="flex flex-wrap items-center gap-3">
                                            <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-good-tint border border-good-line text-good tabular-nums text-xs font-semibold">
                        <Lock className="w-3.5 h-3.5 text-good" />
                        <span>Blind screening: names and contact details are hidden</span>
                      </div>
                      <button
                        onClick={() => setShowBlindScreeningExplanation(!showBlindScreeningExplanation)}
                        className="text-accent hover:text-accent font-semibold hover:underline"
                      >
                        {showBlindScreeningExplanation ? "Hide Explanation" : "Explain Logic"}
                      </button>
                    </div>

                    <div className="flex items-center gap-4">
                      <span className="tabular-nums text-xs text-mute">
                        {rankingData ? `${rankingData.results?.length ?? 0} Candidates Evaluated` : "Ranking"} &bull; <strong className="text-accent">{selectedCandidateIds.size} Selected</strong>
                      </span>
                      {selectedCandidateIds.size > 0 && (
                        <button
                          onClick={() => {
                            setActiveTab("selected-candidates");
                            fetchSelections(activeJob?.id);
                          }}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-solid text-on-solid hover:bg-solid-hover transition"
                        >
                          <span>View Selected Candidates ({selectedCandidateIds.size})</span>
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </div>

                  {showBlindScreeningExplanation && (
                    <div className="p-5 bg-well border border-line rounded-xl text-xs flex flex-col md:flex-row items-stretch gap-6 relative transition-all duration-300">
                      {/* Before: Raw Resume */}
                      <div className="flex-1 p-4 bg-panel border border-line rounded-xl flex flex-col gap-2 relative">
                        <span className="text-xs font-bold text-bad uppercase tracking-wider block mb-1">Before: the resume as sent</span>
                        <div className="space-y-1.5 tabular-nums text-xs text-mute">
                          <div><span className="text-ink font-semibold">Name:</span> <span className="line-through text-bad bg-bad-tint px-1 rounded">Alex Rivera</span></div>
                          <div><span className="text-ink font-semibold">Email:</span> <span className="line-through text-bad bg-bad-tint px-1 rounded">alex.rivera@example.com</span></div>
                          <div><span className="text-ink font-semibold">Location:</span> <span className="line-through text-bad bg-bad-tint px-1 rounded">Detroit, MI</span></div>
                        </div>
                        <div className="mt-3 pt-3 border-t border-line">
                          <span className="text-xs text-mute uppercase tracking-wider block mb-1 font-sans">Job-Relevant Evidence</span>
                          <p className="text-xs text-ink bg-well p-2.5 rounded border-l-2 border-accent italic">
                            "Architected high-throughput FastAPI backends handling 50k req/sec."
                          </p>
                        </div>
                      </div>

                      {/* Glass Lens Transition */}
                      <div className="flex flex-col items-center justify-center shrink-0 text-center gap-1.5 md:w-32 py-4">
                        <div className="w-10 h-10 rounded-xl bg-tint border border-line text-accent flex items-center justify-center shadow-3xs">
                          <Eye className="w-5 h-5" />
                        </div>
                        <span className="text-xs uppercase font-bold tracking-wider text-accent block">Glass Lens</span>
                        <span className="text-xs text-mute leading-relaxed block font-sans">Masking Identity, Preserving Evidence</span>
                      </div>

                      {/* After: Secure Masked Profile */}
                      <div className="flex-1 p-4 bg-panel border border-line rounded-xl flex flex-col gap-2 relative">
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="text-xs font-bold text-good uppercase tracking-wider">After: what the recruiter sees</span>
                          <span className="text-xs uppercase font-bold tracking-wider px-1.5 py-0.5 rounded bg-good-tint text-good border border-good-line">IDENTITY MASKED</span>
                        </div>
                        <div className="space-y-1.5 tabular-nums text-xs text-ink">
                          <div><span className="text-mute font-semibold">Identifier:</span> <span className="px-1 rounded bg-tint text-accent font-bold">Candidate #02</span></div>
                          <div><span className="text-mute font-semibold">Verification Stage:</span> <span className="text-warn font-semibold font-sans">INITIAL EVALUATION</span></div>
                          <div><span className="text-mute font-semibold">Security Level:</span> <span className="text-good font-semibold font-sans">PII Sanitized</span></div>
                        </div>
                        <div className="mt-3 pt-3 border-t border-line">
                          <span className="text-xs text-mute uppercase tracking-wider block mb-1 font-sans">JOB-RELEVANT EVIDENCE</span>
                          <p className="text-xs text-ink bg-well p-2.5 rounded border-l-2 border-accent italic">
                            "Architected high-throughput FastAPI backends handling 50k req/sec."
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                </div>

                <SecondLook ranked={rankingData?.results || []} isRecommended={(c) => c.rank <= 8} isCloseCall={isCloseCall} onOpen={handleOpenInspector} />

                <div className="bg-panel border border-line rounded-xl overflow-hidden">
                  <div className="overflow-x-auto">
                    <table className="block md:table w-full md:min-w-[62rem] text-left border-collapse text-xs">
                      <thead className="hidden md:table-header-group bg-well text-ink border-b border-line uppercase text-xs font-semibold tracking-wider">
                        <tr>
                          <th className="py-3 px-3.5 w-14 text-center">Rank</th>
                          <th className="py-3 px-3.5 min-w-[240px]">Candidate Profile</th>
                          <th className="py-3 px-3.5 w-52 min-w-[180px]">Score Breakdown</th>
                          <th className="py-3 px-3.5 w-44 min-w-[150px]">Evidence Consistency</th>
                          <th className="py-3 px-3.5 w-36 text-center whitespace-nowrap">Recruiter Action</th>
                          <th className="py-3 px-3.5 w-24 text-center whitespace-nowrap">Inspect</th>
                        </tr>
                      </thead>
                      <tbody className="block md:table-row-group divide-y divide-line">
                        {!rankingData && (
                          <tr>
                            <td colSpan={6} className="p-8 text-center text-sm text-soft" role="status">
                              {loading ? "Ranking the applicants. This can take a few seconds." : (
                                <>The ranking could not be loaded.{" "}
                                  <button type="button" onClick={() => fetchRanking(activeJob?.id)} className="text-accent underline">Try again</button>
                                </>
                              )}
                            </td>
                          </tr>
                        )}
                        {rankingData && (rankingData.results?.length ?? 0) === 0 && (
                          <tr>
                            <td colSpan={6} className="py-12 px-6 text-center">
                              <Info className="w-7 h-7 text-accent mx-auto mb-2" />
                              <div className="text-sm font-semibold text-ink">
                                No candidates have applied to this role yet
                              </div>
                              <p className="text-xs text-mute mt-1 max-w-md mx-auto">
                                Share the role&apos;s application link (Copy Link on the Job Openings screen).
                                Applicants appear here once they submit a resume. Each role only ranks its own applicants.
                              </p>
                            </td>
                          </tr>
                        )}
                        {rankingData?.results?.map((cand) => {
                          const isRevealed = Boolean((cand.identity_revealed || revealedIds.has(cand.candidate_id)) && (revealedIdentitiesMap[cand.candidate_id] || cand.revealed_name));
                          const revealedName = revealedIdentitiesMap[cand.candidate_id]?.name || cand.revealed_name;
                          const finalPct = Math.round(cand.final_score * 100);

                          return (
                            <tr key={cand.candidate_id} className="grid grid-cols-[2rem_1fr_auto] items-center gap-x-3 gap-y-3 p-4 md:table-row md:p-0 hover:bg-hover transition">
                              <td className="self-start md:py-3 md:px-3.5 md:text-center tabular-nums font-medium text-mute">
                                {String(tiedRank(cand)).padStart(2, '0')}{isTied(cand) && <span title="Same score as someone else, so neither is ahead">=</span>}
                              </td>

                              <td className="col-span-2 min-w-0 md:whitespace-nowrap md:py-3 md:px-3.5">
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="font-semibold text-ink text-sm md:text-xs">
                                    {isRevealed ? `${cand.blind_label} • ${revealedName}` : cand.blind_label}
                                  </span>
                                  {isRevealed ? (
                                    <span className="text-xs px-2 py-0.5 rounded tabular-nums font-bold bg-tint text-accent border border-line flex items-center gap-1">
                                      <Unlock className="w-3 h-3 text-accent" />
                                      <span>Identity Revealed</span>
                                    </span>
                                  ) : (
                                    <span className="text-xs px-1.5 py-0.5 rounded tabular-nums text-mute bg-raised border border-line flex items-center gap-1">
                                      <Lock className="w-2.5 h-2.5 text-mute" />
                                      <span>Masked</span>
                                    </span>
                                  )}
                                  <AccountConfirmedBadge confirmed={isAccountConfirmed(cand.candidate_id)} />
                                  <ParsingIntegrityBadge
                                    status={cand.parsing_integrity_status}
                                    reasons={cand.parsing_integrity_reasons}
                                  />
                                  {cand.is_close_match && cand.close_match_with && (
                                    <button
                                      onClick={() => openCompare(cand.candidate_id, cand.close_match_with)}
                                      title={`Scores within 2.5% of ${cand.close_match_with}. Compare their evidence side by side.`}
                                      className="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded font-medium bg-tint text-accent border border-line hover:bg-hover transition"
                                    >
                                      <Scale className="w-3 h-3 text-accent" />
                                      <span>Close Match &bull; Compare</span>
                                    </button>
                                  )}
                                </div>
                                <div className="text-xs text-mute flex flex-wrap items-center gap-x-2 mt-1 md:mt-0.5 font-sans">
                                  <span>{cand.years_experience} yrs relevant experience</span>
                                  <span>&bull;</span>
                                  <span>Test: {Math.round(cand.assessment_score * 100)}%</span>
                                  <span>&bull;</span>
                                  <span className="text-accent font-medium">{cand.match_tier}</span>
                                </div>
                              </td>

                              <td className="col-start-2 col-span-2 md:py-3 md:px-3.5">
                                <div className="flex items-baseline justify-between gap-3 mb-1 whitespace-nowrap tabular-nums">
                                  <span className="text-base font-bold text-ink">{finalPct}%</span>
                                  <span className="text-xs text-mute">Resume {Math.round(cand.skill_score*100)}%</span>
                                </div>
                                <div className="w-full bg-raised rounded-full h-2 overflow-hidden flex">
                                  <div
                                    className="bg-solid h-full"
                                    style={{ width: `${cand.skill_score * 50}%` }}
                                    title={`Resume: ${(cand.skill_score * 50).toFixed(1)}%`}
                                  />
                                  <div
                                    className="bg-accent h-full"
                                    style={{ width: `${cand.assessment_score * 30}%` }}
                                    title={`Assessment: ${(cand.assessment_score * 30).toFixed(1)}%`}
                                  />
                                  <div
                                    className="bg-accent-deep h-full"
                                    style={{ width: `${cand.exp_score * 20}%` }}
                                    title={`Experience: ${(cand.exp_score * 20).toFixed(1)}%`}
                                  />
                                </div>
                              </td>

                              <td className="col-start-2 col-span-2 md:py-3 md:px-3.5 whitespace-nowrap">
                                <span className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded font-medium ${
                                  cand.consistency?.is_consistent
                                    ? "bg-good-tint text-good border border-good-line"
                                    : "bg-warn-tint text-warn border border-warn-line"
                                }`}>
                                  {cand.consistency?.is_consistent ? <CheckCircle2 className="w-3 h-3 text-good" /> : <AlertTriangle className="w-3 h-3 text-warn" />}
                                  <span>{cand.consistency?.badge_label || "Not checked"}</span>
                                </span>
                              </td>

                              <td className="col-start-2 md:py-3 md:px-3.5 md:text-center whitespace-nowrap">
                                <div className="inline-flex items-center gap-2">
                                  {(() => {
                                    const cState = getCandidateSelectionState(cand.candidate_id);
                                    if (cState === "SELECTED") {
                                      return (
                                        <button
                                          onClick={() => handleToggleSelection(cand.candidate_id)}
                                          disabled={!session.can("hire")}
                                          className="disabled:opacity-60 disabled:pointer-events-none px-3 py-1 rounded-md text-xs font-semibold bg-good-tint text-good border border-good-line font-bold flex items-center gap-1 hover:bg-good-line transition"
                                          title="Candidate selected for review. Click to remove."
                                        >
                                          <CheckCircle2 className="w-3 h-3 text-good" />
                                          <span>Selected</span>
                                        </button>
                                      );
                                    }
                                    if (cState === "DECLINED") {
                                      return (
                                        <button
                                          onClick={() => handleToggleSelection(cand.candidate_id)}
                                          disabled={!session.can("hire")}
                                          className="disabled:opacity-60 disabled:pointer-events-none px-3 py-1 rounded-md text-xs font-semibold bg-bad-tint text-bad border border-bad-line flex items-center gap-1 hover:bg-bad-line transition"
                                          title="Candidate declined / not selected. Click to select."
                                        >
                                          <X className="w-3 h-3 text-bad" />
                                          <span>Not Selected</span>
                                        </button>
                                      );
                                    }
                                    return (
                                      <button
                                        onClick={() => handleToggleSelection(cand.candidate_id)}
                                          disabled={!session.can("hire")}
                                        className="disabled:opacity-60 disabled:pointer-events-none px-3 py-1 rounded-md text-xs font-semibold bg-panel text-soft border border-line hover:bg-hover transition flex items-center gap-1"
                                        title="Click to select candidate"
                                      >
                                        <Plus className="w-3 h-3 text-mute" />
                                        <span>Select</span>
                                      </button>
                                    );
                                  })()}
                                </div>
                              </td>

                              <td className="md:py-3 md:px-3.5 md:text-center whitespace-nowrap">
                                <button
                                  onClick={() => handleOpenInspector(cand)}
                                  className="px-3 py-1.5 rounded-md text-xs font-medium bg-panel hover:bg-hover text-accent border border-line transition inline-flex items-center gap-1 shrink-0"
                                >
                                  <Eye className="w-3.5 h-3.5" />
                                  <span>Inspect</span>
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}

            
            {/* TAB 3: AI LEARNING & QUALITY AUDITOR */}
            {activeTab === "ai-learning" && (
              <div className="flex flex-col gap-6">
                {/* Header Banner */}
                <div className="bg-panel border border-line rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <span className="text-xs uppercase tracking-wider text-accent font-bold">Feedback Learning Layer</span>
                    <h3 className="text-lg font-semibold text-ink mt-0.5">
                      AI Output Quality &amp; Human-Supervised Improvement
                    </h3>
                    <p className="text-xs text-mute mt-1">
                      Learns strictly from feedback on AI output quality &bull; Protected proxy attributes quarantined &bull; Human approval required &bull; Final scoring formula untouched
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => {
                        fetchLearningAnalysis();
                        fetchSystemEvaluation();
                      }}
                      disabled={learningLoading || evaluatingSystem}
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${learningLoading ? 'animate-spin' : ''}`} />
                      <span>{learningLoading ? "Analyzing..." : "Re-Analyze Feedback"}</span>
                    </button>
                  </div>
                </div>

                
                {/* QUANTITATIVE ACCURACY & RANKING QUALITY BENCHMARK */}
                <div className="p-6 rounded-2xl bg-panel border border-line space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <BarChart3 className="w-4 h-4 text-accent" />
                        <span className="text-xs uppercase tracking-wider text-accent font-bold">
                          SYSTEM ACCURACY &amp; RANKING BENCHMARK
                        </span>
                      </div>
                      <h4 className="text-sm font-bold text-ink mt-0.5">
                        Compared with reference labels{evaluationData?.dataset_size ? ` (${evaluationData.dataset_size} pairs, ${evaluationData.candidates_evaluated} profiles)` : ""}
                      </h4>
                    </div>
                    <span className="text-xs tabular-nums px-3 py-1 rounded-full bg-well text-mute border border-line font-semibold">
                      Controlled demonstration benchmark &mdash; not a production accuracy claim.
                    </span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 tabular-nums text-center">
                    <div className="p-4 rounded-xl bg-well border border-line">
                      <span className="text-xs text-mute block mb-1">3-Class Classification Accuracy</span>
                      <span className="text-2xl font-extrabold text-ink">
                        {evaluationData?.overall_accuracy_pct != null ? `${evaluationData.overall_accuracy_pct}%` : "\u2014"}
                      </span>
                      <span className="text-xs text-mute block mt-1">MATCHED / PARTIAL / MISSING</span>
                    </div>

                    <div className="p-4 rounded-xl bg-well border border-line">
                      <span className="text-xs text-mute block mb-1">Binary Match F1-Score</span>
                      <span className="text-2xl font-extrabold text-good">
                        {evaluationData?.binary_metrics ? `${(evaluationData.binary_metrics.f1_score * 100).toFixed(1)}%` : "\u2014"}
                      </span>
                      <span className="text-xs text-good block mt-1">Precision &amp; Recall on Match</span>
                    </div>

                    <div className="p-4 rounded-xl bg-well border border-line">
                      <span className="text-xs text-mute block mb-1">NDCG@10 Ranking Quality</span>
                      <span className="text-2xl font-extrabold text-accent">
                        {evaluationData?.ranking_metrics ? `${(evaluationData.ranking_metrics.ndcg_at_10 * 100).toFixed(1)}%` : "\u2014"}
                      </span>
                      <span className="text-xs text-accent block mt-1">Relative Top Candidate Order</span>
                    </div>
                  </div>

                  <p className="text-xs text-mute leading-relaxed">
                    Evaluates requirement semantic classification and final deterministic ranking against a fixed set of reference labels. Semantic similarity percentages represent vector cosine match; final candidate ranking is strictly computed by the locked 50/30/20 deterministic engine.
                  </p>
                </div>

                {/* What people said about the AI's output */}
                <div className="space-y-3">
                  <h4 className="text-sm font-bold text-ink">AI output that people marked correct</h4>
                  {Object.keys(learningData?.ratings_by_feature || {}).length === 0 ? (
                    <p className="text-sm text-mute">{learningData ? "No ratings yet." : learningLoading ? "Loading..." : "Not loaded."}</p>
                  ) : (
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                      {Object.entries(learningData.ratings_by_feature).map(([feat, { correct, total }]) => (
                        <div key={feat} className="p-4 bg-panel border border-line">
                          <div className="text-xs text-mute font-semibold capitalize">{feat.replace(/_/g, " ").toLowerCase()}</div>
                          <div className="text-2xl font-bold tabular-nums text-ink mt-1">{correct} of {total}</div>
                          <div className="w-full bg-raised h-1.5 mt-2 overflow-hidden">
                            <div className="bg-good-solid h-full" style={{ width: `${(correct / total) * 100}%` }} />
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Gemini Learning Summary Card */}
                {learningData?.gemini_summary && (
                  <div className="p-5 rounded-xl bg-tint border border-line text-xs text-accent space-y-3">
                    <div className="flex items-center gap-2 font-bold uppercase tracking-wider text-xs">
                      <Sparkles className="w-4 h-4 text-accent" />
                      <span>Gemini Quality Synthesis &amp; Pattern Diagnosis</span>
                    </div>
                    <p className="leading-relaxed font-medium">
                      {learningData.gemini_summary.recurring_pattern || learningData.gemini_summary.executive_summary}
                    </p>
                    {learningData.gemini_summary.recommended_improvement && (
                      <div className="p-3 rounded-lg bg-panel border border-line tabular-nums text-xs">
                        <strong>Proposed Action:</strong> {learningData.gemini_summary.recommended_improvement}
                      </div>
                    )}
                  </div>
                )}

                {/* Recurring AI Issues & Recommended Improvements */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="p-5 rounded-xl bg-panel border border-line space-y-3">
                    <div className="flex items-center justify-between border-b border-line pb-2">
                      <span className="text-xs font-bold text-warn flex items-center gap-1.5">
                        <AlertTriangle className="w-4 h-4 text-warn" />
                        Detected Recurring AI Errors
                      </span>
                      <span className="text-xs tabular-nums font-bold px-2 py-0.5 rounded bg-well text-soft border border-line">
                        {learningData?.recurring_issues?.length ?? "\u2014"} Patterns
                      </span>
                    </div>

                    <div className="space-y-2.5">
                      {learningData && !learningData.recurring_issues?.length && <p className="text-sm text-mute">No error has been reported twice.</p>}
                      {(learningData?.recurring_issues || []).map((iss, i) => (
                        <div key={i} className="p-3 rounded-lg bg-well border border-line text-xs space-y-1">
                          <div className="flex items-center justify-between font-semibold text-ink">
                            <span>{iss.issue}</span>
                            <span className="px-1.5 py-0.5 rounded text-xs tabular-nums bg-bad-tint text-bad border border-bad-line">
                              {iss.frequency} reports
                            </span>
                          </div>
                          {iss.evidence_examples?.length > 0 && (
                            <p className="text-xs text-mute italic pl-2 border-l-2 border-warn-line">
                              &ldquo;{iss.evidence_examples[0]}&rdquo;
                            </p>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="p-5 rounded-xl bg-panel border border-line space-y-3">
                    <div className="flex items-center justify-between border-b border-line pb-2">
                      <span className="text-xs font-bold text-good flex items-center gap-1.5">
                        <CheckCircle2 className="w-4 h-4 text-good" />
                        Recommended Improvements (Human-Supervised)
                      </span>
                      <span className="text-xs tabular-nums font-bold px-2 py-0.5 rounded bg-good-tint text-good border border-good-line">
                        A person decides
                      </span>
                    </div>

                    <div className="space-y-2.5">
                      {learningData && !learningData.recurring_issues?.length && <p className="text-sm text-mute">Nothing to suggest yet.</p>}
                      {(learningData?.recurring_issues || []).map((iss) => (
                        <div key={iss.feature + iss.target} className="p-3 bg-panel border border-line text-xs flex items-start justify-between gap-3">
                          <div className="space-y-1">
                            <p className="text-soft leading-relaxed">{iss.improvement}</p>
                            {iss.approval && <p className="text-good">Approved by {iss.approval.by}, {new Date(iss.approval.at).toLocaleString()}</p>}
                          </div>
                          {!iss.approval && (session.can("review") ? (
                            <button
                              onClick={() => handleApproveImprovement(iss)}
                              className="px-2.5 py-1 text-xs font-medium bg-tint text-accent border border-line hover:bg-hover shrink-0"
                            >
                              Approve
                            </button>
                          ) : <span className="text-mute shrink-0">Needs a reviewer or admin</span>)}
                        </div>
                      ))}
                      {learningData?.recurring_issues?.length > 0 && (
                        <p className="text-xs text-mute">Approvals go in the audit log. They don&rsquo;t change any score or the AI by themselves.</p>
                      )}
                    </div>
                  </div>
                </div>

                {/* Quarantined Proxy Biases (Safety Gate) */}
                <div className="p-5 rounded-xl bg-panel border border-line space-y-3">
                  <div className="flex items-center justify-between border-b border-line pb-2">
                    <span className="text-xs font-bold text-bad flex items-center gap-1.5">
                      <Shield className="w-4 h-4 text-bad" />
                      Safety Gate: Quarantined Feedback (Proxy Bias Prevention)
                    </span>
                    <span className="text-xs tabular-nums font-bold px-2 py-0.5 rounded bg-bad-tint text-bad border border-bad-line">
                      {learningData?.quarantined_proxy_biases?.length ?? "\u2014"} Blocked
                    </span>
                  </div>

                  <p className="text-xs text-mute">
                    Feedback attempting to use protected proxies (e.g. employment gaps, college tier, location, age) is strictly quarantined and excluded from model learning rules.
                  </p>

                  {(learningData?.quarantined_proxy_biases || []).length > 0 ? (
                    <div className="space-y-2">
                      {learningData.quarantined_proxy_biases.map((qb, i) => (
                        <div key={i} className="p-3 rounded-lg bg-bad-tint border border-bad-line text-xs flex items-start justify-between gap-3">
                          <div>
                            <span className="font-bold text-bad">Blocked Feedback: &ldquo;{qb.comment}&rdquo;</span>
                            <div className="text-xs text-bad mt-1 tabular-nums">{qb.reason}</div>
                          </div>
                          <span className="px-2 py-0.5 rounded text-xs font-bold bg-bad-solid text-white shrink-0">
                            QUARANTINED
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : learningData && (
                    <div className="p-3 rounded-lg bg-good-tint border border-good-line text-xs text-good">
                      No feedback has been blocked.
                    </div>
                  )}
                </div>

                {/* Full Feedback Event Log */}
                <div className="p-5 rounded-xl bg-panel border border-line space-y-3">
                  <span className="text-xs font-bold text-ink uppercase tracking-wider">
                    Recent AI Feedback Audit History ({feedbackHistory.length} events)
                  </span>

                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs border border-line rounded-lg">
                      <thead className="bg-well text-ink font-semibold text-xs uppercase border-b border-line">
                        <tr>
                          <th className="py-2.5 px-3">Target</th>
                          <th className="py-2.5 px-3">Feature</th>
                          <th className="py-2.5 px-3">Type</th>
                          <th className="py-2.5 px-3">Comment</th>
                          <th className="py-2.5 px-3">Safety Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {feedbackHistory.map((fb, idx) => (
                          <tr key={idx} className="hover:bg-hover">
                            <td className="py-2 px-3 font-semibold text-ink">{fb.target}</td>
                            <td className="py-2 px-3 tabular-nums text-xs text-mute">{fb.ai_feature}</td>
                            <td className="py-2 px-3">
                              <span className={`px-2 py-0.5 rounded text-xs font-bold ${
                                fb.feedback_type === 'CORRECT' ? 'bg-good-tint text-good' :
                                fb.feedback_type === 'PARTIALLY_CORRECT' ? 'bg-well text-soft' :
                                'bg-bad-tint text-bad'
                              }`}>
                                {fb.feedback_type}
                              </span>
                            </td>
                            <td className="py-2 px-3 text-soft max-w-xs truncate">{fb.comment || "—"}</td>
                            <td className="py-2 px-3">
                              <span className={`px-2 py-0.5 rounded text-xs tabular-nums font-bold ${
                                fb.status === 'PROXY_BIAS_RISK' ? 'bg-bad-tint text-bad' : 'bg-good-tint text-good'
                              }`}>
                                {fb.status}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}

            
            {/* TAB: SELECTED CANDIDATES POOL (HUMAN DECISION STAGE) */}
            {activeTab === "selected-candidates" && (
              <div className="flex flex-col gap-6">
                {/* Header Banner */}
                <div className="bg-panel border border-line rounded-2xl p-6 flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <UserCheck className="w-5 h-5 text-accent" />
                      <span className="text-xs uppercase tracking-wider text-accent font-bold">
                        HUMAN DECISION STAGE
                      </span>
                    </div>
                    <h3 className="text-xl font-bold text-ink mt-1">
                      Selected Candidates
                    </h3>
                    <p className="text-xs text-mute mt-1">
                      {selectedCandidates.length} candidates shortlisted for further review &bull; GlassBox provides decision support; humans make the final decision.
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => setActiveTab("ranking")}
                      className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-soft border border-line transition flex items-center gap-1.5"
                    >
                      <ArrowLeft className="w-3.5 h-3.5" />
                      <span>Back to Ranking</span>
                    </button>
                  </div>
                </div>

                {/* Status KPI Summary Grid */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 tabular-nums">
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <span className="text-xs text-mute uppercase block">Active Selected Pool</span>
                    <div className="text-2xl font-bold text-accent mt-1">
                      {selectedCandidates.filter(s => s.status !== 'REJECTED').length}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <span className="text-xs text-mute uppercase block">Identities Revealed</span>
                    <div className="text-2xl font-bold text-accent mt-1">
                      {selectedCandidates.filter(s => (s.identity_revealed || revealedIds.has(s.candidate_id)) && s.status !== 'REJECTED').length}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <span className="text-xs text-mute uppercase block">Final Interview</span>
                    <div className="text-2xl font-bold text-good mt-1">
                      {selectedCandidates.filter(s => s.status === 'FINAL_INTERVIEW').length}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <span className="text-xs text-mute uppercase block">Rejected in Review</span>
                    <div className="text-2xl font-bold text-bad mt-1">
                      {selectedCandidates.filter(s => s.status === 'REJECTED').length}
                    </div>
                  </div>
                </div>

                {/* Selected Candidates List */}
                {selectedCandidates.length === 0 ? (
                  <div className="p-12 text-center rounded-2xl bg-panel border border-line space-y-3">
                    <UserCheck className="w-10 h-10 text-mute mx-auto opacity-50" />
                    <h4 className="text-base font-semibold text-ink">No Candidates Selected Yet</h4>
                    <p className="text-xs text-mute max-w-md mx-auto">
                      Go to the Candidate Ranking table and click <strong>[+ Select]</strong> to add qualified candidates to your final review pool.
                    </p>
                    <button
                      onClick={() => setActiveTab("ranking")}
                      className="px-4 py-2 rounded-xl text-xs font-semibold bg-solid text-on-solid"
                    >
                      Go to Candidate Ranking
                    </button>
                  </div>
                ) : (
                  <div className="space-y-4">
                    {[...selectedCandidates]
                      // Final interview first, then selected, rejected always last.
                      // Array sort is stable, so ranking order is kept within each group.
                      .sort((x, y) => {
                        const order = { FINAL_INTERVIEW: 0, SELECTED: 1, REJECTED: 2 };
                        return (order[x.status] ?? 1) - (order[y.status] ?? 1);
                      })
                      .map((cand) => {
                      const isRevealed = Boolean(cand.identity_revealed || revealedIds.has(cand.candidate_id));
                      const identityInfo = isRevealed ? (revealedIdentitiesMap[cand.candidate_id] || cand) : null;
                      const displayName = isRevealed && identityInfo?.name ? `${cand.blind_label} • ${identityInfo.name}` : cand.blind_label;

                      return (
                        <div
                          key={cand.candidate_id}
                          className={`p-6 rounded-2xl bg-panel border transition space-y-4 ${
                            cand.status === 'FINAL_INTERVIEW'
                              ? "border-good-line bg-gradient-to-r from-panel to-good-tint"
                              : cand.status === 'REJECTED'
                              ? "border-bad-line opacity-80"
                              : "border-line"
                          }`}
                        >
                          {/* Top Row: Identifier, Score, Status */}
                          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3">
                            <div className="flex items-center gap-3">
                              <span className="text-base font-bold text-ink">{displayName}</span>
                              <span className="text-xs px-2.5 py-0.5 rounded-full tabular-nums font-bold bg-tint text-accent border border-line">
                                GlassBox Score: {percent(cand.final_score)}{cand.match_tier ? ` (${cand.match_tier})` : ""}
                              </span>
                            </div>

                            <div className="flex items-center gap-2">
                              {cand.status === 'FINAL_INTERVIEW' ? (
                                <span className="text-xs px-3 py-1 rounded-full tabular-nums font-bold bg-good-tint text-good border border-good-line flex items-center gap-1.5">
                                  <CheckCircle2 className="w-3.5 h-3.5 text-good" />
                                  <span>FINAL INTERVIEW</span>
                                </span>
                              ) : cand.status === 'REJECTED' ? (
                                <span className="text-xs px-3 py-1 rounded-full tabular-nums font-bold bg-bad-tint text-bad border border-bad-line flex items-center gap-1.5">
                                  <X className="w-3.5 h-3.5 text-bad" />
                                  <span>REJECTED</span>
                                </span>
                              ) : (
                                <span className="text-xs px-3 py-1 rounded-full tabular-nums font-bold bg-well text-soft border border-line flex items-center gap-1.5">
                                  <UserCheck className="w-3.5 h-3.5 text-accent" />
                                  <span>SELECTED FOR REVIEW</span>
                                </span>
                              )}
                            </div>
                          </div>

                          {/* Middle: Qualifications & Status Banner */}
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs tabular-nums">
                            <div className="p-3 rounded-xl bg-well border border-line">
                              <span className="text-mute block text-xs">Relevant Experience</span>
                              <strong className="text-sm text-ink">{cand.years_experience == null ? "Not available" : `${cand.years_experience} Years`}</strong>
                            </div>
                            <div className="p-3 rounded-xl bg-well border border-line">
                              <span className="text-mute block text-xs">Role Assessment</span>
                              <strong className="text-sm text-accent">{percent(cand.assessment_score)}</strong>
                            </div>
                            <div className="p-3 rounded-xl bg-well border border-line">
                              <span className="text-mute block text-xs">Evidence Consistency</span>
                              <strong className={`text-sm ${cand.consistency ? (cand.consistency.is_consistent ? "text-good" : "text-warn") : "text-mute"}`}>{cand.consistency?.badge_label || "Not checked"}</strong>
                            </div>
                          </div>

                          {/* Identity Card or Blind Isolation Notice */}
                          {cand.status !== 'REJECTED' && (<>
                          {isRevealed && identityInfo?.name ? (
                            <div className="p-4 rounded-xl bg-tint border border-line space-y-2 text-xs">
                              <div className="flex items-center justify-between">
                                <span className="font-bold text-accent flex items-center gap-1.5">
                                  <Unlock className="w-4 h-4 text-accent" />
                                  <span>Identity Revealed &bull; Score: {percent(cand.final_score)} &bull; Evidence Reviewed &bull; Decision X-Ray Available</span>
                                </span>
                                <span className="text-xs tabular-nums text-mute">
                                  Audited Reveal
                                </span>
                              </div>
                              <div className="flex flex-wrap items-center gap-4 text-xs font-sans text-ink">
                                <div><strong>Candidate:</strong> {identityInfo.name}</div>
                                <div><strong>University:</strong> {identityInfo.college || "Not stated"}</div>
                                <div><strong>Location:</strong> {identityInfo.location || "Not stated"}</div>
                                <div><strong>Email:</strong> {identityInfo.email || "Not stated"}</div>
                              </div>
                              <p className="text-xs text-accent tabular-nums italic pt-1 border-t border-line">
                                &ldquo;Identity was hidden during screening and revealed only after recruiter selection.&rdquo;
                              </p>
                            </div>
                          ) : (
                            <div className="p-3.5 rounded-xl bg-well border border-line flex items-center justify-between text-xs">
                              <div className="flex items-center gap-2 text-mute">
                                <Lock className="w-4 h-4 text-mute" />
                                <span>Identity attributes remain isolated in audit vault during candidate comparison.</span>
                              </div>
                              {session.can("identity") && (<button
                                onClick={async () => {
                                  await handleRevealIdentity(cand.candidate_id);
                                  await fetchSelections(activeJob?.id);
                                }}
                                className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-panel hover:bg-hover text-accent border border-accent transition flex items-center gap-1.5"
                              >
                                <Unlock className="w-3.5 h-3.5 text-accent" />
                                <span>Reveal Identity</span>
                              </button>)}
                            </div>
                          )}
                          </>)}

                          {/* Final Human Decision Actions */}
                          <div className="pt-2 flex flex-wrap items-center justify-between gap-3 border-t border-line">
                            <div className="flex items-center gap-2">
                              <button
                                onClick={() => handleOpenInspector(cand)}
                                className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-accent border border-line transition flex items-center gap-1"
                              >
                                <Eye className="w-3.5 h-3.5" />
                                <span>Inspect Evidence</span>
                              </button>

                              {session.can("hire") && (<button
                                onClick={() => handleToggleSelection(cand.candidate_id)}
                                className="px-3 py-1.5 rounded-lg text-xs font-medium text-mute hover:text-bad hover:bg-bad-tint transition"
                              >
                                Remove from Pool
                              </button>)}
                            </div>

                            <div className="flex items-center gap-2">
                              {cand.status === 'REJECTED' && (
                                <span className="text-xs text-bad font-medium">
                                  Rejected in final review — no further actions.
                                </span>
                              )}

                              {cand.status !== 'FINAL_INTERVIEW' && cand.status !== 'REJECTED' && (
                                session.can("hire") && (<button
                                  onClick={() => handleUpdateSelectionStatus(cand.candidate_id, "FINAL_INTERVIEW", "Advanced to Final Interview")}
                                  className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-solid hover:bg-solid-hover text-on-solid transition flex items-center gap-1.5"
                                >
                                  <CheckCircle2 className="w-3.5 h-3.5" />
                                  <span>Move to Final Interview</span>
                                </button>)
                              )}

                              {cand.status !== 'REJECTED' && (
                                session.can("hire") && (<button
                                  onClick={() => handleUpdateSelectionStatus(cand.candidate_id, "REJECTED", "Rejected in Final Review")}
                                  className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-bad-tint hover:bg-bad-line text-bad border border-bad-line transition"
                                >
                                  Reject Candidate
                                </button>)
                              )}
                            </div>
                          </div>

                          {cand.status !== 'REJECTED' && session.can("identity") && (<>
                          {/* POST-SHORTLIST VERIFICATION Section */}
                          <div className="mt-4 pt-4 border-t border-line bg-well -mx-6 -mb-6 p-6 rounded-b-2xl">
                            <div className="flex flex-wrap items-center justify-between mb-3 gap-2">
                              <div className="flex items-center gap-2">
                                <Shield className="w-4 h-4 text-accent" />
                                <span className="text-xs uppercase tracking-wider text-ink font-bold">
                                  POST-SHORTLIST VERIFICATION
                                </span>
                              </div>
                              
                              <div className="flex items-center gap-1.5 text-xs tabular-nums">
                                <span className="text-mute">Status:</span>
                                <span className={`font-bold px-2 py-0.5 rounded ${
                                  (() => {
                                    const vStatus = verifications[cand.candidate_id]?.status || "Not Requested";
                                    if (vStatus === "Verified") return "bg-good-tint text-good border border-good-line";
                                    if (vStatus === "Human Review Required" || vStatus === "Conflict Detected" || vStatus === "Unresolved") return "bg-bad-tint text-bad border border-bad-line";
                                    if (vStatus === "Awaiting Consent" || vStatus === "Consent Received" || vStatus === "LinkedIn Connected" || vStatus === "Evidence Review") return "bg-well text-warn border border-warn-line";
                                    return "bg-raised text-soft border border-line";
                                  })()
                                }`}>
                                  {verifications[cand.candidate_id]?.status || "Not Requested"}
                                </span>
                              </div>
                            </div>

                            {/* State 1: Not Requested */}
                            {(!verifications[cand.candidate_id] || verifications[cand.candidate_id]?.status === "Not Requested") && (
                              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs font-sans">
                                <span className="text-mute leading-relaxed">
                                  Professional identity and cross-document verification have not been requested for this shortlisted candidate.
                                </span>
                                <button
                                  onClick={() => {
                                    setRequestingVerificationCandidate(cand);
                                    setIsVerificationRequestModalOpen(true);
                                  }}
                                  className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-solid text-on-solid hover:bg-solid-hover transition self-start sm:self-center shrink-0"
                                >
                                  Request Verification
                                </button>
                              </div>
                            )}

                            {/* State 2: Awaiting Consent / Other active states */}
                            {verifications[cand.candidate_id] && verifications[cand.candidate_id]?.status !== "Not Requested" && (
                              <div className="space-y-4">
                                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs tabular-nums">
                                  <div className="p-3 bg-panel border border-line rounded-xl flex flex-col justify-between">
                                    <span className="text-mute block text-xs uppercase font-semibold">Consent Status</span>
                                    <strong className={`text-xs mt-1 block ${verifications[cand.candidate_id]?.consent_status === 'Granted' ? 'text-good' : 'text-mute'}`}>
                                      {verifications[cand.candidate_id]?.consent_status || "Awaiting Consent"}
                                    </strong>
                                  </div>

                                  <div className="p-3 bg-panel border border-line rounded-xl flex flex-col justify-between">
                                    <span className="text-mute block text-xs uppercase font-semibold">LinkedIn Sign-In</span>
                                    <strong className="text-xs mt-1 block text-ink">
                                      {isAccountConfirmed(cand.candidate_id) ? '\u2713 Account Confirmed' : 'Not Confirmed'}
                                    </strong>
                                  </div>

                                  <div className="p-3 bg-panel border border-line rounded-xl flex flex-col justify-between">
                                    <span className="text-mute block text-xs uppercase font-semibold">Supporting Documents</span>
                                    <strong className="text-xs mt-1 block text-ink">
                                      {verifications[cand.candidate_id]?.documents?.length || 0} received
                                    </strong>
                                  </div>

                                  <div className="p-3 bg-panel border border-line rounded-xl flex flex-col justify-between">
                                    <span className="text-mute block text-xs uppercase font-semibold font-sans">Original Score</span>
                                    <strong className="text-xs mt-1 block text-accent font-bold">
                                      {percent(cand.final_score)} (Unchanged)
                                    </strong>
                                  </div>
                                </div>

                                {/* Sandbox Action to Simulate Candidate Consent Portal */}
                                <div className="p-3 rounded-lg bg-tint border border-line flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs font-sans">
                                  <span className="text-accent font-medium">✨ Recruiter Testing Sandbox: Simulate Candidate Action</span>
                                  <button
                                    onClick={() => openVerificationScreen(verifications[cand.candidate_id])}
                                    className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-solid text-on-solid hover:bg-solid-hover transition shrink-0"
                                  >
                                    Open Candidate Verification Screen
                                  </button>
                                </div>

                                {/* Cross-document Claim Comparison UI */}
                                {verifications[cand.candidate_id]?.claims && verifications[cand.candidate_id]?.claims.length > 0 && (
                                  <div className="space-y-3 pt-2 font-sans">
                                    <div className="text-xs font-bold text-ink uppercase tracking-wider">
                                      Cross-Source Evidence Comparison
                                      {verifications[cand.candidate_id].claims.some(c => c.simulated) && (
                                        <span className="ml-2 px-2 py-0.5 rounded bg-warn-tint text-warn border border-warn-line normal-case">Simulated demo document</span>
                                      )}
                                    </div>
                                    <div className="border border-line rounded-lg overflow-hidden bg-panel">
                                      <table className="w-full text-left text-xs">
                                        <thead className="bg-well text-ink font-semibold border-b border-line tabular-nums">
                                          <tr>
                                            <th className="py-2 px-3">Claim Attribute</th>
                                            <th className="py-2 px-3">Resume Statement</th>
                                            <th className="py-2 px-3">Supporting Evidence</th>
                                            <th className="py-2 px-3">Verdict</th>
                                          </tr>
                                        </thead>
                                        <tbody className="divide-y divide-line">
                                          {verifications[cand.candidate_id].claims.map((claim, cIdx) => (
                                            <tr key={cIdx} className="hover:bg-hover">
                                              <td className="py-2 px-3 font-semibold text-ink">{claim.claim}</td>
                                              <td className="py-2 px-3 text-soft">{claim.resume}</td>
                                              <td className="py-2 px-3 text-soft">{claim.document}</td>
                                              <td className="py-2 px-3">
                                                <span className={`px-2 py-0.5 rounded text-xs tabular-nums font-bold ${
                                                  claim.status === 'CONSISTENT' 
                                                    ? 'bg-good-tint text-good border border-good-line'
                                                    : 'bg-bad-tint text-bad border border-bad-line'
                                                }`}>
                                                  {claim.status}
                                                </span>
                                              </td>
                                            </tr>
                                          ))}
                                        </tbody>
                                      </table>
                                    </div>

                                    {/* Warnings if difference detected */}
                                    {verifications[cand.candidate_id].claims.some(c => c.status === 'DIFFERENCE DETECTED') && (
                                      <div className="p-3.5 rounded-lg bg-bad-tint border border-bad-line text-bad text-xs space-y-2">
                                        <div className="font-bold flex items-center gap-1.5">
                                          <AlertTriangle className="w-4 h-4" />
                                          <span>CROSS-DOCUMENT INCONSISTENCY DETECTED</span>
                                        </div>
                                        <p className="leading-relaxed">
                                          GlassBox identified a difference between candidate-provided experience chronology and the uploaded supporting verification certificate. 
                                          <strong> This is an evidence conflict, not a fraud determination.</strong> Human recruiter review is required.
                                        </p>
                                        <div className="pt-1 flex flex-wrap items-center gap-2">
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Accept Clarification", "Candidate clarified experience discrepancy.")}
                                            className="px-3 py-1.5 rounded bg-panel border border-line-strong text-soft hover:bg-hover font-semibold transition text-xs"
                                          >
                                            Accept Clarification
                                          </button>
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Verified", "Recruiter marked candidate verified.")}
                                            className="px-3 py-1.5 rounded bg-good-solid hover:bg-good-solid-hover text-white font-semibold transition text-xs"
                                          >
                                            Mark Verified
                                          </button>
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Unresolved", "Marked unresolved.")}
                                            className="px-3 py-1.5 rounded bg-panel border border-line-strong text-bad hover:bg-bad-tint font-semibold transition text-xs"
                                          >
                                            Mark Unresolved
                                          </button>
                                        </div>
                                      </div>
                                    )}

                                    {verifications[cand.candidate_id].claims.some(c => c.status === 'NEEDS HUMAN CHECK') && (
                                      <div className="p-3.5 rounded-lg bg-warn-tint border border-warn-line text-warn text-xs space-y-2">
                                        <p>GlassBox has not read this document. Open it yourself, then record what you found.</p>
                                        <div className="flex flex-wrap gap-2">
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Verified", "Recruiter read the document and marked it verified.")}
                                            className="px-3 py-1.5 rounded bg-good-solid hover:bg-good-solid-hover text-white font-semibold transition"
                                          >
                                            I read it and it matches
                                          </button>
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Unresolved", "Recruiter could not confirm the claims.")}
                                            className="px-3 py-1.5 rounded bg-panel border border-line-strong text-bad hover:bg-bad-tint font-semibold transition"
                                          >
                                            Mark Unresolved
                                          </button>
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                          </>)}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* TAB: SEMANTIC MATCH HEATMAP */}
            {activeTab === "semantic-heatmap" && (
              <div className="flex flex-col gap-4">
                <div className="bg-panel border border-line rounded-xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                      <BarChart3 className="w-5 h-5 text-accent" />
                      <span>Semantic Match Heatmap</span>
                      <span className="text-xs px-2 py-0.5 rounded tabular-nums font-medium bg-tint text-accent border border-line">
                        Local Embeddings
                      </span>
                    </h3>
                    <p className="text-xs text-mute mt-0.5 max-w-3xl">
                      Every ranked candidate against every required skill. Click any cell to see the
                      confidence score and the reason the matcher assigned that state. Identities stay masked.
                    </p>
                  </div>
                  <button
                    onClick={() => fetchSemanticHeatmap(activeJob?.id)}
                    disabled={heatmapLoading}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50 shrink-0"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${heatmapLoading ? 'animate-spin' : ''}`} />
                    <span>{heatmapLoading ? "Computing..." : "Recompute"}</span>
                  </button>
                </div>

                {/* Legend */}
                {!heatmapLoading && !heatmapError && heatmapData?.candidates?.length > 0 && (
                  <div className="flex flex-wrap items-center gap-3 text-xs text-mute px-1">
                    <span className="font-semibold text-soft">Legend:</span>
                    {Object.entries(HEATMAP_STATES).map(([key, st]) => (
                      <span key={key} className="inline-flex items-center gap-1.5">
                        <span className={`w-3.5 h-3.5 rounded border ${st.bg} ${st.border}`} />
                        <span>{st.label}</span>
                      </span>
                    ))}
                  </div>
                )}

                {/* Loading: skeleton grid rather than a blank screen */}
                {heatmapLoading && (
                  <div className="bg-panel border border-line rounded-xl p-5 space-y-3">
                    <div className="flex items-center gap-2 text-xs text-mute">
                      <RefreshCw className="w-4 h-4 text-accent animate-spin" />
                      <span>
                        Computing semantic matches across the shortlist. This runs locally and may
                        take a few seconds.
                      </span>
                    </div>
                    <div className="space-y-2">
                      {[...Array(6)].map((_, rowIdx) => (
                        <div key={rowIdx} className="flex items-center gap-2">
                          <div className="h-7 w-36 rounded bg-raised animate-pulse shrink-0" />
                          {[...Array(6)].map((__, colIdx) => (
                            <div
                              key={colIdx}
                              className="h-7 flex-1 min-w-[56px] rounded bg-raised animate-pulse"
                              style={{ animationDelay: `${(rowIdx + colIdx) * 60}ms` }}
                            />
                          ))}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Error */}
                {!heatmapLoading && heatmapError && (
                  <div className="bg-bad-tint border border-bad-line rounded-xl p-5 flex items-start gap-3">
                    <AlertTriangle className="w-5 h-5 text-bad mt-0.5 shrink-0" />
                    <div className="text-xs">
                      <strong className="block text-bad mb-0.5">Could not build the heatmap</strong>
                      <p className="text-soft">{heatmapError}</p>
                    </div>
                  </div>
                )}

                {/* Empty states */}
                {!heatmapLoading && !heatmapError && heatmapData && (heatmapData.candidates?.length === 0 || heatmapData.required_skills?.length === 0) && (
                  <div className="bg-panel border border-line rounded-xl p-10 text-center space-y-2">
                    <Info className="w-8 h-8 text-accent mx-auto" />
                    <h4 className="text-sm font-semibold text-ink">
                      {heatmapData.required_skills?.length === 0
                        ? "This job has no required skills defined"
                        : "No candidates have been ranked for this job yet"}
                    </h4>
                    <p className="text-xs text-mute max-w-md mx-auto">
                      {heatmapData.message ||
                        (heatmapData.required_skills?.length === 0
                          ? "Add required skills to the role, then recompute the heatmap."
                          : "Upload or seed candidates and run the ranking first.")}
                    </p>
                  </div>
                )}

                {/* The matrix */}
                {!heatmapLoading && !heatmapError && heatmapData?.candidates?.length > 0 && heatmapData?.required_skills?.length > 0 && (
                  <div className="bg-panel border border-line rounded-xl overflow-hidden">
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[52rem] text-xs border-collapse">
                        <thead>
                          <tr className="bg-well border-b border-line">
                            <th className="sticky left-0 z-10 bg-well text-left py-3 px-3.5 font-semibold text-mute uppercase tracking-wider text-xs min-w-[150px]">
                              Candidate
                            </th>
                            {heatmapData.required_skills.map((skill) => (
                              <th
                                key={skill}
                                className="py-3 px-2 font-semibold text-soft text-center min-w-[92px] max-w-[130px]"
                                title={skill}
                              >
                                <span className="block truncate">{skill}</span>
                              </th>
                            ))}
                            <th className="py-3 px-3 font-semibold text-mute uppercase tracking-wider text-xs text-center whitespace-nowrap">
                              Coverage
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {heatmapData.candidates.map((cand) => (
                            <tr key={cand.candidate_id} className="border-b border-line last:border-0 hover:bg-hover transition">
                              <td className="sticky left-0 z-10 bg-panel py-2 px-3.5 whitespace-nowrap">
                                <div className="flex items-center gap-2">
                                  <span className="tabular-nums text-xs text-mute">
                                    #{String(cand.rank ?? "-").padStart(2, "0")}
                                  </span>
                                  <span className="font-semibold text-ink">{cand.blind_label}</span>
                                </div>
                              </td>

                              {cand.cells.map((cell) => {
                                const st = heatmapStyle(cell.state);
                                const isOpen =
                                  heatmapCell?.candidate_id === cand.candidate_id &&
                                  heatmapCell?.cell?.requirement === cell.requirement;
                                return (
                                  <td key={cell.requirement} className="py-1.5 px-1 text-center">
                                    <button
                                      type="button"
                                      data-heatmap-cell
                                      onClick={(e) => {
                                        const r = e.currentTarget.getBoundingClientRect();
                                        setHeatmapCell(
                                          isOpen
                                            ? null
                                            : {
                                                candidate_id: cand.candidate_id,
                                                blind_label: cand.blind_label,
                                                cell,
                                                rect: { top: r.top, bottom: r.bottom, left: r.left, width: r.width }
                                              }
                                        );
                                      }}
                                      title={`${cand.blind_label} — ${cell.requirement}: ${st.label} (${Math.round((cell.confidence || 0) * 100)}% confidence)`}
                                      className={`w-full h-8 rounded border tabular-nums font-bold text-xs transition hover:ring-2 hover:ring-accent ${st.bg} ${st.text} ${st.border} ${isOpen ? "ring-2 ring-accent" : ""}`}
                                    >
                                      {Math.round((cell.confidence || 0) * 100)}%
                                    </button>
                                  </td>
                                );
                              })}

                              <td className="py-2 px-3 text-center whitespace-nowrap">
                                <span className="tabular-nums font-bold text-ink">
                                  {cand.summary?.matched ?? 0}/{heatmapData.required_skills.length}
                                </span>
                                <span className="block text-xs text-mute">
                                  +{cand.summary?.partial ?? 0} partial
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    {/* Why this cell is this color -- the "semantic" part.
                        Anchored next to the clicked cell rather than below the grid. */}
                    {heatmapCell && (
                      <div
                        ref={heatmapPopoverRef}
                        role="dialog"
                        className="fixed z-50 w-[380px] max-w-[calc(100vw-24px)] bg-panel border border-line rounded-xl shadow-2xl p-4 text-xs space-y-2"
                        style={(() => {
                          const W = 380, GAP = 8, EST_H = 260;
                          const r = heatmapCell.rect || { top: 120, bottom: 120, left: 24, width: 0 };
                          const left = Math.min(
                            Math.max(12, r.left + r.width / 2 - W / 2),
                            Math.max(12, window.innerWidth - W - 12)
                          );
                          const fitsBelow = r.bottom + GAP + EST_H <= window.innerHeight;
                          return fitsBelow
                            ? { top: r.bottom + GAP, left }
                            : { top: Math.max(12, r.top - GAP), left, transform: "translateY(-100%)" };
                        })()}
                      >
                        <div className="flex items-start justify-between gap-3">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-semibold text-ink">{heatmapCell.blind_label}</span>
                            <span className="text-mute">&bull;</span>
                            <span className="font-semibold text-soft">{heatmapCell.cell.requirement}</span>
                            <span className={`text-xs px-2 py-0.5 rounded border font-bold ${heatmapStyle(heatmapCell.cell.state).bg} ${heatmapStyle(heatmapCell.cell.state).text} ${heatmapStyle(heatmapCell.cell.state).border}`}>
                              {heatmapStyle(heatmapCell.cell.state).label}
                            </span>
                            <span className="text-xs px-2 py-0.5 rounded tabular-nums bg-panel text-ink border border-line">
                              {Math.round((heatmapCell.cell.confidence || 0) * 100)}% confidence
                            </span>
                          </div>
                          <button
                            onClick={() => setHeatmapCell(null)}
                            className="p-1 rounded text-mute hover:text-ink hover:bg-hover shrink-0"
                            title="Dismiss"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>

                        {heatmapCell.cell.reason && (
                          <p className="text-soft leading-relaxed">{heatmapCell.cell.reason}</p>
                        )}

                        {heatmapCell.cell.matched_subskills?.length > 0 && (
                          <div className="flex flex-wrap items-center gap-1">
                            <span className="text-mute">Matched sub-skills:</span>
                            {heatmapCell.cell.matched_subskills.map((sub) => (
                              <span key={sub} className="px-2 py-0.5 rounded bg-panel text-soft border border-line">
                                {sub}
                              </span>
                            ))}
                          </div>
                        )}

                        {quotable(heatmapCell.cell.candidate_evidence) && (
                          <div className="pt-1.5 border-t border-line">
                            <span className="text-mute block mb-0.5">Closest resume evidence:</span>
                            <p className="tabular-nums text-xs text-soft leading-relaxed italic">
                              &ldquo;{heatmapCell.cell.candidate_evidence}&rdquo;
                            </p>
                          </div>
                        )}

                        <p className="text-xs text-mute italic pt-1 border-t border-line">
                          Semantic evidence is an explanation of the ranking inputs — this view does not
                          change any candidate&apos;s score.
                        </p>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* TAB 2: OVERRIDE AUDITOR */}
            {activeTab === "auditor" && (
              <div className="flex flex-col gap-6">
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <div className="text-xs text-mute">Total Evaluated</div>
                    <div className="text-2xl font-bold tabular-nums text-ink mt-1">
                      {rankingData?.results?.length ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <div className="text-xs text-mute">AI-Human Agreements</div>
                    <div className="text-2xl font-bold tabular-nums text-good mt-1">
                      {identityAudit?.total_agreements ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <div className="text-xs text-mute">Human Overrides</div>
                    <div className="text-2xl font-bold tabular-nums text-warn mt-1">
                      {identityAudit?.total_overrides ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <div className="text-xs text-mute">Too Close To Call</div>
                    <div className="text-2xl font-bold tabular-nums text-ink mt-1">
                      {identityAudit?.total_close_calls ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <div className="text-xs text-mute">Identities Revealed</div>
                    <div className="text-2xl font-bold tabular-nums text-accent mt-1">
                      {identityAudit?.total_identities_revealed ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-panel border border-line">
                    <div className="text-xs text-mute">Post-Reveal Overrides</div>
                    <div className="text-2xl font-bold tabular-nums text-accent mt-1">
                      {identityAudit?.post_reveal_overrides ?? 0}
                    </div>
                  </div>
                </div>
                {(identityAudit?.total_replaced_decisions > 0 || identityAudit?.total_withdrawn_decisions > 0) && (
                  <p className="text-sm text-mute">
                    Only the latest decision on each person is counted. Not counted:{" "}
                    {identityAudit.total_replaced_decisions} replaced by a later decision, {identityAudit.total_withdrawn_decisions} undone by deselecting. They stay in the audit log.
                  </p>
                )}

                <div className="bg-panel border border-line rounded-xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                      <FileText className="w-5 h-5 text-accent" />
                      <span>Export Audit Report</span>
                    </h3>
                    <p className="text-xs text-mute mt-0.5 max-w-2xl">
                      Compiles every candidate&apos;s timeline, recruiter overrides, verification
                      events and identity-reveal history for this role into one document.
                      PDF is the full narrative record; CSV is a one-row-per-candidate quick scan.
                    </p>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => handleExportAuditReport("pdf")}
                      disabled={exportingReport !== null}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                    >
                      {exportingReport === "pdf" ? (
                        <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <FileText className="w-3.5 h-3.5" />
                      )}
                      <span>{exportingReport === "pdf" ? "Generating..." : "Export PDF"}</span>
                    </button>

                    <button
                      onClick={() => handleExportAuditReport("csv")}
                      disabled={exportingReport !== null}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-panel text-soft border border-line hover:bg-hover transition disabled:opacity-50"
                    >
                      {exportingReport === "csv" ? (
                        <RefreshCw className="w-3.5 h-3.5 animate-spin text-accent" />
                      ) : (
                        <BarChart3 className="w-3.5 h-3.5 text-mute" />
                      )}
                      <span>{exportingReport === "csv" ? "Generating..." : "Export CSV"}</span>
                    </button>
                  </div>
                </div>

                {exportingReport && (
                  <div className="flex items-center gap-2 text-xs text-mute px-1">
                    <RefreshCw className="w-3.5 h-3.5 text-accent animate-spin" />
                    <span>
                      Compiling the audit trail for every candidate on this role. This may take a few
                      seconds on a large shortlist — the download starts automatically when it&apos;s ready.
                    </span>
                  </div>
                )}

                {/* ---- Recruiter Bias Fingerprint: all qualifying pairs at once ---- */}
                <div className="bg-panel border border-line rounded-xl p-5 space-y-4">
                  <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                    <div>
                      <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                        <BarChart3 className="w-5 h-5 text-accent" />
                        <span>Recruiter Bias Fingerprint</span>
                        {fingerprint?.significant_pairs > 0 && (
                          <span className="text-xs px-2 py-0.5 rounded tabular-nums font-bold bg-bad-tint text-bad border border-bad-line">
                            {fingerprint.significant_pairs} flagged
                          </span>
                        )}
                      </h3>
                      <p className="text-xs text-mute mt-0.5 max-w-3xl">
                        Every proxy group found in the override history, tested pairwise with the same
                        Fisher&apos;s exact test — so you see the whole pattern without choosing a comparison first.
                      </p>
                    </div>
                    <button
                      onClick={fetchBiasFingerprint}
                      disabled={fingerprintLoading}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-panel text-soft border border-line hover:bg-hover transition disabled:opacity-50 shrink-0"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${fingerprintLoading ? 'animate-spin text-accent' : 'text-mute'}`} />
                      <span>{fingerprintLoading ? "Computing..." : "Refresh"}</span>
                    </button>
                  </div>

                  {fingerprintLoading && (
                    <div className="space-y-2 py-2">
                      {[...Array(4)].map((_, i) => (
                        <div key={i} className="h-7 rounded bg-raised animate-pulse" style={{ animationDelay: `${i * 80}ms` }} />
                      ))}
                    </div>
                  )}

                  {!fingerprintLoading && fingerprintError && (
                    <div className="p-3 rounded-lg bg-bad-tint border border-bad-line text-xs flex items-start gap-2">
                      <AlertTriangle className="w-4 h-4 text-bad mt-0.5 shrink-0" />
                      <span className="text-soft">{fingerprintError}</span>
                    </div>
                  )}

                  {!fingerprintLoading && !fingerprintError && fingerprint && (
                    <>
                      {/* Per-group raw override rates, highest first */}
                      {fingerprint.group_rates?.length > 0 ? (
                        <div className="space-y-2">
                          <h4 className="text-xs font-bold text-ink uppercase tracking-wider">
                            Override Rate by Proxy Group
                          </h4>
                          {fingerprint.group_rates.map((g) => {
                            const pct = Math.round((g.override_rate || 0) * 100);
                            return (
                              <div key={g.proxy_group} className="flex items-center gap-3 text-xs">
                                <span className="w-32 shrink-0 tabular-nums text-soft truncate" title={g.proxy_group}>
                                  {g.proxy_group}
                                </span>
                                <div className="flex-1 h-5 bg-raised rounded overflow-hidden border border-line">
                                  <div
                                    className={`h-full transition-all ${pct >= 50 ? "bg-warn-solid" : "bg-solid"}`}
                                    style={{ width: `${Math.max(pct, 2)}%` }}
                                    title={`${g.overrides} overrides of ${g.total_decisions} decisions`}
                                  />
                                </div>
                                <span className="w-12 text-right tabular-nums font-bold text-ink">{pct}%</span>
                                <span className="w-24 text-xs text-mute shrink-0">
                                  {g.overrides}/{g.total_decisions} decisions
                                </span>
                                {!g.qualifies_for_testing && (
                                  <span
                                    className="text-xs px-1.5 py-0.5 rounded bg-well text-mute border border-line shrink-0"
                                    title={`Fewer than ${fingerprint.minimum_events_per_group} recommended decisions — below the engine's minimum sample threshold, so this group is not tested.`}
                                  >
                                    not tested
                                  </span>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      ) : (
                        <p className="text-xs text-mute">
                          No recruiter decision events have been recorded yet.
                        </p>
                      )}

                      {/* Pairwise comparisons, or the insufficient-data message */}
                      {fingerprint.insufficient_data ? (
                        <div className="p-4 rounded-xl border bg-well border-line text-mute flex items-start gap-3">
                          <Info className="w-5 h-5 text-accent mt-0.5 shrink-0" />
                          <div className="text-xs space-y-1">
                            <span className="block font-bold text-ink">
                              {fingerprint.insufficient_data_detail?.flag || "INSUFFICIENT DATA"}
                            </span>
                            <p className="leading-relaxed">
                              {fingerprint.insufficient_data_detail?.interpretation}
                            </p>
                            <p className="italic text-xs">
                              {fingerprint.insufficient_data_detail?.disclaimer}
                            </p>
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-2">
                          <h4 className="text-xs font-bold text-ink uppercase tracking-wider">
                            Pairwise Comparisons ({fingerprint.pairs_tested})
                          </h4>
                          <div className="grid grid-cols-1 lg:grid-cols-2 gap-2">
                            {fingerprint.pairwise_results.map((pr, idx) => (
                              <div
                                key={`${pr.group_a}-${pr.group_b}-${idx}`}
                                className={`p-3 rounded-xl border text-xs ${
                                  pr.insufficient_data || pr.flag === "INSUFFICIENT DATA"
                                    ? "bg-well border-line text-mute"
                                    : pr.is_significant
                                      ? "bg-bad-tint border-bad-line text-bad"
                                      : "bg-good-tint border-good-line text-good"
                                }`}
                              >
                                <div className="flex items-start gap-2">
                                  <div className="shrink-0 mt-0.5">
                                    {pr.insufficient_data || pr.flag === "INSUFFICIENT DATA" ? (
                                      <Info className="w-4 h-4 text-accent" />
                                    ) : pr.is_significant ? (
                                      <AlertTriangle className="w-4 h-4 text-bad" />
                                    ) : (
                                      <CheckCircle2 className="w-4 h-4 text-good" />
                                    )}
                                  </div>
                                  <div className="space-y-1 min-w-0">
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="tabular-nums font-bold text-ink">
                                        {pr.group_a} vs {pr.group_b}
                                      </span>
                                      {pr.p_value !== null && pr.p_value !== undefined ? (
                                        <span className="text-xs px-1.5 py-0.5 rounded tabular-nums font-bold bg-panel text-ink border border-line">
                                          p = {pr.p_value}
                                        </span>
                                      ) : (
                                        <span className="text-xs px-1.5 py-0.5 rounded tabular-nums bg-panel text-mute border border-line">
                                          no p-value
                                        </span>
                                      )}
                                    </div>
                                    <span className="block font-bold">{pr.flag}</span>
                                    <p className="leading-relaxed text-soft">{pr.interpretation}</p>
                                    {pr.disclaimer && (
                                      <p className="italic text-xs text-mute">{pr.disclaimer}</p>
                                    )}
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Identity-reveal divergence */}
                      {fingerprint.identity_reveal_divergence && (
                        <div className="p-3 rounded-xl border border-line bg-tint text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                          <div className="flex items-start gap-2">
                            <Eye className="w-4 h-4 text-accent mt-0.5 shrink-0" />
                            <div>
                              <span className="block font-bold text-accent">Identity Reveal Divergence</span>
                              <p className="text-soft leading-relaxed max-w-xl">
                                {fingerprint.identity_reveal_divergence.interpretation}
                              </p>
                            </div>
                          </div>
                          <div className="flex items-center gap-4 shrink-0">
                            <div className="text-center">
                              <span className="block text-xl font-bold tabular-nums text-accent">
                                {Math.round((fingerprint.identity_reveal_divergence.decision_divergence_rate || 0) * 100)}%
                              </span>
                              <span className="block text-xs text-mute">divergence rate</span>
                            </div>
                            <div className="text-center">
                              <span className="block text-xl font-bold tabular-nums text-accent">
                                {fingerprint.identity_reveal_divergence.post_reveal_overrides ?? 0}
                                <span className="text-mute">/{fingerprint.identity_reveal_divergence.total_identities_revealed ?? 0}</span>
                              </span>
                              <span className="block text-xs text-mute">post-reveal overrides</span>
                            </div>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>

                <div className="bg-panel border border-line rounded-xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                      <Scale className="w-5 h-5 text-accent" />
                      <span>Recruiter Override Disparity Testing</span>
                      <span className="text-xs px-2 py-0.5 rounded tabular-nums font-medium bg-tint text-accent border border-line">
                        Fisher&apos;s Exact Test
                      </span>
                    </h3>
                    <p className="text-xs text-mute mt-0.5">
                      Audits whether recruiter overrides away from system recommendations correlate with demographic proxy groups.
                    </p>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="flex items-center gap-2 bg-well border border-line rounded-lg px-3 py-1.5 text-xs">
                      <span className="text-mute">Compare:</span>
                      <select
                        value={auditGroupA}
                        onChange={(e) => setAuditGroupA(e.target.value)}
                        className="bg-panel text-ink rounded px-2 py-1 border border-line focus:outline-none"
                      >
                        <option value="has_gap">has_gap</option>
                        <option value="tier3">tier3</option>
                        <option value="zip_48201">zip_48201</option>
                      </select>
                      <span className="text-mute font-bold">vs</span>
                      <select
                        value={auditGroupB}
                        onChange={(e) => setAuditGroupB(e.target.value)}
                        className="bg-panel text-ink rounded px-2 py-1 border border-line focus:outline-none"
                      >
                        <option value="no_gap">no_gap</option>
                        <option value="tier1">tier1</option>
                        <option value="zip_94103">zip_94103</option>
                      </select>
                    </div>

                    <button
                      onClick={runAudit}
                      disabled={auditLoading}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${auditLoading ? 'animate-spin' : ''}`} />
                      <span>Run Audit Test</span>
                    </button>
                  </div>
                </div>

                {auditResult && (
                  <div className={`p-5 rounded-xl border flex flex-col md:flex-row md:items-center justify-between gap-4 ${
                    auditResult.insufficient_data || auditResult.flag === "INSUFFICIENT DATA"
                      ? "bg-well border-line text-mute"
                      : auditResult.is_significant
                        ? "bg-bad-tint border-bad-line text-bad"
                        : "bg-good-tint border-good-line text-good"
                  }`}>
                    <div className="flex items-start gap-3">
                      <div className="p-2 rounded-lg bg-panel border border-line">
                        {auditResult.insufficient_data || auditResult.flag === "INSUFFICIENT DATA" ? (
                          <Info className="w-5 h-5 text-accent" />
                        ) : auditResult.is_significant ? (
                          <AlertTriangle className="w-5 h-5 text-bad" />
                        ) : (
                          <CheckCircle2 className="w-5 h-5 text-good" />
                        )}
                      </div>
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className={`text-base font-bold ${
                            auditResult.insufficient_data || auditResult.flag === "INSUFFICIENT DATA"
                              ? "text-ink"
                              : ""
                          }`}>
                            {auditResult.flag}
                          </span>
                          {auditResult.p_value !== null && auditResult.p_value !== undefined && !auditResult.insufficient_data ? (
                            <span className="text-xs px-2 py-0.5 rounded tabular-nums font-bold bg-panel text-ink border border-line">
                              p = {auditResult.p_value}
                            </span>
                          ) : (
                            <span className="text-xs px-2 py-0.5 rounded tabular-nums font-medium bg-raised text-mute border border-line">
                              No p-value (Insufficient Sample)
                            </span>
                          )}
                        </div>
                        <p className="text-xs mt-1 text-soft leading-relaxed max-w-2xl">
                          {auditResult.interpretation}
                        </p>
                        {auditResult.contingency_table && (
                          <div className="mt-2 text-xs tabular-nums text-mute flex gap-4">
                            <span>{auditResult.group_a || "Group A"} overrides: {auditResult.contingency_table?.group_a_overridden ?? 0}/{ (auditResult.contingency_table?.group_a_overridden ?? 0) + (auditResult.contingency_table?.group_a_concurred ?? 0) }</span>
                            <span>{auditResult.group_b || "Group B"} overrides: {auditResult.contingency_table?.group_b_overridden ?? 0}/{ (auditResult.contingency_table?.group_b_overridden ?? 0) + (auditResult.contingency_table?.group_b_concurred ?? 0) }</span>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </main>

      {session.demo && session.can("hire") && jobsList.length > 0 && (
        <GuidedTour done={tourDone} onGo={goToTourStep} onRestart={() => setTourDone(new Set())} />
      )}

      {/* ========================================================================= */}
      {/* ✏️ EDIT ROLE / DESCRIPTION MODAL                                          */}
      {/* ========================================================================= */}
      {editingJob && (
        <Modal label="Edit role" onClose={() => setEditingJob(null)}>
          <div className="bg-panel border border-line rounded-2xl max-w-3xl w-full p-6 shadow-2xl flex flex-col gap-4 max-h-[92vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div className="flex items-center gap-2">
                <Edit3 className="w-5 h-5 text-accent" />
                <h3 className="text-base font-semibold text-ink">Edit Role &bull; {editingJob.job_code}</h3>
              </div>
              <button
                onClick={() => setEditingJob(null)}
                className="p-1 rounded-lg text-mute hover:text-ink hover:bg-hover"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex flex-col gap-4 text-xs">
              <div>
                <label htmlFor="field-job-title-2" className="block text-xs font-medium text-ink mb-1">Job Title</label>
                <input id="field-job-title-2"
                  type="text"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="w-full bg-panel border border-line rounded-lg px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent"
                />
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-xs font-medium text-ink">Job Description</label>
                  <button
                    type="button"
                    onClick={handleReanalyzeEditJD}
                    disabled={editAnalyzing}
                    className="text-xs text-accent hover:underline font-medium inline-flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3 h-3 ${editAnalyzing ? 'animate-spin' : ''}`} />
                    <span>Re-Analyze with AI</span>
                  </button>
                </div>
                <textarea
                  rows={6}
                  aria-label="Job description"
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  className="w-full bg-panel border border-line rounded-lg p-3 text-xs text-ink tabular-nums leading-relaxed focus:outline-none focus:border-accent"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold text-ink uppercase tracking-wider mb-1.5">
                    Required Skills ({editReqSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1 p-2.5 bg-well border border-line rounded-lg min-h-[70px]">
                    {editReqSkills.map((s) => (
                      <span key={s} className="text-xs px-2 py-0.5 rounded bg-panel text-soft border border-line flex items-center gap-1">
                        <span>{s}</span>
                        <button aria-label={`Remove ${s}`} onClick={() => setEditReqSkills(prev => prev.filter(x => x !== s))} className="text-mute hover:text-bad">
                          <X className="w-2.5 h-2.5" />
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      aria-label="Add a required skill"
                      value={editNewReqSkill}
                      onChange={(e) => setEditNewReqSkill(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && editNewReqSkill.trim()) {
                          setEditReqSkills(prev => [...prev, editNewReqSkill.trim()]);
                          setEditNewReqSkill("");
                        }
                      }}
                      placeholder="Add required..."
                      className="flex-1 bg-panel border border-line rounded-lg px-2.5 py-1 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (editNewReqSkill.trim()) {
                          setEditReqSkills(prev => [...prev, editNewReqSkill.trim()]);
                          setEditNewReqSkill("");
                        }
                      }}
                      className="px-2.5 py-1 rounded bg-panel border border-line text-xs font-medium"
                    >
                      Add
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-ink uppercase tracking-wider mb-1.5">
                    Preferred Skills ({editPrefSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1 p-2.5 bg-well border border-line rounded-lg min-h-[70px]">
                    {editPrefSkills.map((s) => (
                      <span key={s} className="text-xs px-2 py-0.5 rounded bg-panel text-accent border border-line flex items-center gap-1">
                        <span>{s}</span>
                        <button aria-label={`Remove ${s}`} onClick={() => setEditPrefSkills(prev => prev.filter(x => x !== s))} className="text-mute hover:text-bad">
                          <X className="w-2.5 h-2.5" />
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      aria-label="Add a preferred skill"
                      value={editNewPrefSkill}
                      onChange={(e) => setEditNewPrefSkill(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && editNewPrefSkill.trim()) {
                          setEditPrefSkills(prev => [...prev, editNewPrefSkill.trim()]);
                          setEditNewPrefSkill("");
                        }
                      }}
                      placeholder="Add preferred..."
                      className="flex-1 bg-panel border border-line rounded-lg px-2.5 py-1 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (editNewPrefSkill.trim()) {
                          setEditPrefSkills(prev => [...prev, editNewPrefSkill.trim()]);
                          setEditNewPrefSkill("");
                        }
                      }}
                      className="px-2.5 py-1 rounded bg-panel border border-line text-xs font-medium"
                    >
                      Add
                    </button>
                  </div>
                </div>
              </div>

              <div>
                <label htmlFor="field-minimum-experience-years" className="block text-xs font-medium text-ink mb-1">Minimum Experience (Years)</label>
                <input id="field-minimum-experience-years"
                  type="number"
                  step="0.5"
                  value={editMinExp}
                  onChange={(e) => setEditMinExp(parseFloat(e.target.value) || 0)}
                  className="w-24 bg-panel border border-line rounded-lg px-3 py-1.5 text-xs text-ink tabular-nums font-bold"
                />
              </div>
            </div>

            <div className="pt-3 border-t border-line flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditingJob(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-mute hover:bg-hover"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSaveEditRole}
                disabled={savingEdit}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
              >
                {savingEdit ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* CLOSE-MATCH EVIDENCE DIFF                                                */}
      {/* ========================================================================= */}
      {comparePair && (
        <Modal label="Compare two candidates" onClose={closeCompare}>
          <div className="bg-panel border border-line rounded-2xl max-w-5xl w-full p-6 shadow-2xl flex flex-col gap-4 max-h-[92vh] overflow-y-auto">
            <div className="flex items-start justify-between border-b border-line pb-3">
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-tint text-accent border border-line">
                  <Scale className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="text-lg font-semibold text-ink">Evidence Comparison</h3>
                    {compareData?.is_close_match && (
                      <span className="text-xs px-2 py-0.5 rounded tabular-nums font-bold bg-tint text-accent border border-line">
                        Close Match
                      </span>
                    )}
                    {compareData && !compareData.is_close_match && (
                      <span className="text-xs px-2 py-0.5 rounded tabular-nums bg-well text-mute border border-line">
                        Not flagged as a close match
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-mute mt-0.5">
                    Same evidence the individual panels show, aligned requirement by requirement.
                  </p>
                </div>
              </div>
              <button
                onClick={closeCompare}
                className="p-1 rounded-lg text-mute hover:text-ink hover:bg-hover"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {compareLoading && (
              <div className="py-10 text-center space-y-2">
                <RefreshCw className="w-6 h-6 text-accent animate-spin mx-auto" />
                <p className="text-xs text-mute">Compiling both candidates&apos; evidence...</p>
              </div>
            )}

            {!compareLoading && compareError && (
              <div className="p-4 rounded-xl bg-bad-tint border border-bad-line flex items-start gap-3">
                <AlertTriangle className="w-5 h-5 text-bad mt-0.5 shrink-0" />
                <div className="text-xs">
                  <strong className="block text-bad mb-0.5">Could not compare these candidates</strong>
                  <p className="text-soft">{compareError}</p>
                </div>
              </div>
            )}

            {!compareLoading && !compareError && compareData && (
              <>
                {/* ---- Score breakdown comparison ---- */}
                <div className="shrink-0 rounded-xl border border-line overflow-x-auto">
                  <table className="w-full min-w-[36rem] text-xs border-collapse">
                    <thead>
                      <tr className="bg-well border-b border-line">
                        <th className="text-left py-2.5 px-3 font-semibold text-mute uppercase tracking-wider text-xs">
                          Score Component
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-ink text-center">
                          {compareData.candidate_a.blind_label}
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-ink text-center">
                          {compareData.candidate_b.blind_label}
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-mute uppercase tracking-wider text-xs text-center">
                          Delta
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {compareData.diff.decision_logic_diff.components.map((comp) => {
                        const isDriver =
                          compareData.diff.decision_logic_diff.score_driver?.component === comp.component;
                        const label = comp.component
                          .replace(/_/g, " ")
                          .replace(/\b\w/g, (ch) => ch.toUpperCase());
                        return (
                          <tr
                            key={comp.component}
                            className={`border-b border-line ${isDriver ? "bg-warn-tint" : ""}`}
                          >
                            <td className="py-2 px-3">
                              <span className="text-soft">{label}</span>
                              <span className="text-xs text-mute tabular-nums ml-1.5">
                                x{comp.weight}
                              </span>
                              {isDriver && (
                                <span className="ml-2 text-xs px-1.5 py-0.5 rounded font-semibold bg-warn-solid text-white">
                                  drove the gap
                                </span>
                              )}
                            </td>
                            <td className="py-2 px-3 text-center tabular-nums font-bold text-ink">
                              {Math.round(comp.candidate_a * 100)}%
                            </td>
                            <td className="py-2 px-3 text-center tabular-nums font-bold text-ink">
                              {Math.round(comp.candidate_b * 100)}%
                            </td>
                            <td className={`py-2 px-3 text-center tabular-nums font-bold ${
                              comp.delta > 0 ? "text-good" : comp.delta < 0 ? "text-bad" : "text-mute"
                            }`}>
                              {comp.delta > 0 ? "+" : ""}{Math.round(comp.delta * 100)}%
                            </td>
                          </tr>
                        );
                      })}
                      <tr className="bg-well font-bold">
                        <td className="py-2.5 px-3 text-ink">Final Score</td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-accent">
                          {Math.round(compareData.diff.decision_logic_diff.final_score.candidate_a * 100)}%
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-accent">
                          {Math.round(compareData.diff.decision_logic_diff.final_score.candidate_b * 100)}%
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-ink">
                          {compareData.diff.decision_logic_diff.final_score.delta > 0 ? "+" : ""}
                          {Math.round(compareData.diff.decision_logic_diff.final_score.delta * 100)}%
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                {compareData.diff.decision_logic_diff.score_driver && (
                  <p className="text-xs text-warn bg-warn-tint border border-warn-line rounded-lg p-2.5">
                    The score gap is driven mainly by{" "}
                    <strong>
                      {compareData.diff.decision_logic_diff.score_driver.component.replace(/_/g, " ")}
                    </strong>
                    , which contributes{" "}
                    <span className="tabular-nums font-bold">
                      {Math.abs(Math.round(compareData.diff.decision_logic_diff.score_driver.weighted_delta * 1000) / 10)}%
                    </span>{" "}
                    of the difference in favour of{" "}
                    {compareData.diff.decision_logic_diff.score_driver.favors === "a"
                      ? compareData.candidate_a.blind_label
                      : compareData.candidate_b.blind_label}
                    .
                  </p>
                )}

                {/* ---- Per-requirement evidence diff ---- */}
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold text-ink uppercase tracking-wider">
                    Requirement Evidence
                  </h4>
                  <span className="text-xs text-mute">
                    {compareData.diff.requirements_differing} of {compareData.diff.requirements_compared} requirements differ
                  </span>
                </div>

                <div className="shrink-0 rounded-xl border border-line overflow-x-auto">
                  <table className="w-full min-w-[40rem] text-xs border-collapse">
                    <thead>
                      <tr className="bg-well border-b border-line">
                        <th className="text-left py-2.5 px-3 font-semibold text-mute uppercase tracking-wider text-xs">
                          Requirement
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-ink text-center">
                          {compareData.candidate_a.blind_label}
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-ink text-center">
                          {compareData.candidate_b.blind_label}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {compareData.diff.requirement_diffs.map((rd) => {
                        const sa = heatmapStyle(rd.candidate_a.state);
                        const sb = heatmapStyle(rd.candidate_b.state);
                        return (
                          <tr
                            key={rd.requirement}
                            className={`border-b border-line last:border-0 ${
                              rd.states_differ ? "bg-warn-tint" : ""
                            }`}
                          >
                            <td className="py-2 px-3 align-top">
                              <span className="text-soft font-medium">{rd.requirement}</span>
                              {rd.states_differ && (
                                <span className="block text-xs text-warn mt-0.5">differs</span>
                              )}
                            </td>
                            {[rd.candidate_a, rd.candidate_b].map((side, sideIdx) => {
                              const st = sideIdx === 0 ? sa : sb;
                              return (
                                <td key={sideIdx} className="py-2 px-3 align-top text-center">
                                  <span
                                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border tabular-nums font-bold text-xs ${st.bg} ${st.text} ${st.border}`}
                                    title={side.reason || ""}
                                  >
                                    {st.label} &bull; {Math.round((side.confidence || 0) * 100)}%
                                  </span>
                                  {quotable(side.candidate_evidence) && (
                                    <p className="text-xs text-mute italic mt-1 leading-snug text-left">
                                      &ldquo;{side.candidate_evidence.length > 110
                                        ? side.candidate_evidence.slice(0, 110) + "..."
                                        : side.candidate_evidence}&rdquo;
                                    </p>
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                <p className="text-xs text-mute italic border-t border-line pt-2">
                  This view reformats existing per-candidate evidence — it does not recompute or change
                  either candidate&apos;s score.
                </p>
              </>
            )}
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* 🔍 DECISION INSPECTOR MODAL WITH REAL RE-ANALYZE WITH AI                 */}
      {/* ========================================================================= */}
      {inspectCandidate && (
        <Modal label="Decision inspector" onClose={() => setInspectCandidate(null)}>
          <div className="bg-panel border border-line rounded-2xl max-w-4xl w-full p-6 shadow-2xl flex flex-col gap-5 max-h-[92vh] overflow-y-auto">
            <div className="flex items-start justify-between border-b border-line pb-4">
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-tint text-accent border border-line">
                  <Eye className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-lg font-semibold text-ink">
                      Decision Inspector: {revealedIds.has(inspectCandidate.candidate_id) && revealedIdentitiesMap[inspectCandidate.candidate_id] ? `${inspectCandidate.blind_label} • ${revealedIdentitiesMap[inspectCandidate.candidate_id].name}` : inspectCandidate.blind_label}
                    </h3>
                    <span className="text-xs px-2 py-0.5 rounded tabular-nums font-bold bg-tint text-accent border border-line">
                      Rank #{inspectCandidate.rank}
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded tabular-nums bg-well text-ink border border-line">
                      Score: {Math.round(inspectCandidate.final_score * 100)}%
                    </span>
                    <AccountConfirmedBadge confirmed={isAccountConfirmed(inspectCandidate.candidate_id)} />
                    <ParsingIntegrityBadge
                      status={inspectCandidate.parsing_integrity_status}
                      reasons={inspectCandidate.parsing_integrity_reasons}
                    />
                  </div>
                  {inspectCandidate.parsing_integrity_status === "LOW_CONFIDENCE" && (
                    <p className="text-xs text-warn mt-1">
                      Check the resume itself: {(inspectCandidate.parsing_integrity_reasons || []).join(" ")}
                    </p>
                  )}
                  {isAccountConfirmed(inspectCandidate.candidate_id) && (
                    <p className="text-xs text-mute mt-1 italic">
                      LinkedIn sign-in confirmed — never used in scoring or ranking.
                    </p>
                  )}
                  <p className="text-xs text-mute mt-0.5">
                    Evidence, the fixed formula behind the score, and tests that challenge it
                  </p>
                </div>
              </div>
              <button
                onClick={() => setInspectCandidate(null)}
                className="p-1 rounded-lg text-mute hover:text-ink hover:bg-hover"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex items-center gap-2 border-b border-line pb-2 shrink-0 overflow-x-auto whitespace-nowrap [&>*]:shrink-0">
              <button
                onClick={() => setInspectorActiveTab("ai-evidence")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "ai-evidence"
                    ? "bg-solid text-on-solid font-semibold"
                    : "bg-panel text-soft hover:bg-hover border border-line"
                }`}
              >
                1. Evidence
              </button>
              <button
                onClick={() => setInspectorActiveTab("decision-logic")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "decision-logic"
                    ? "bg-solid text-on-solid font-semibold"
                    : "bg-panel text-soft hover:bg-hover border border-line"
                }`}
              >
                2. Decision Logic
              </button>
              <button
                onClick={() => setInspectorActiveTab("xray")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "xray"
                    ? "bg-solid text-on-solid font-semibold"
                    : "bg-panel text-soft hover:bg-hover border border-line"
                }`}
              >
                3. Decision X-Ray
              </button>
              <button
                onClick={() => setInspectorActiveTab("timeline")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "timeline"
                    ? "bg-solid text-on-solid font-semibold"
                    : "bg-panel text-soft hover:bg-hover border border-line"
                }`}
              >
                4. Timeline Audit
              </button>
              <button
                onClick={() => setInspectorActiveTab("stability")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "stability"
                    ? "bg-solid text-on-solid font-semibold"
                    : "bg-panel text-soft hover:bg-hover border border-line"
                }`}
              >
                5. Stability Audit
              </button>

              <div className="ml-auto">
                {revealedIds.has(inspectCandidate.candidate_id) && revealedIdentitiesMap[inspectCandidate.candidate_id] ? (
                  <div className="px-3 py-1 rounded-lg bg-tint border border-line text-xs text-accent flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-2">
                    <div className="flex items-center gap-1 font-bold">
                      <UserCheck className="w-3.5 h-3.5 text-accent" />
                      <span>{revealedIdentitiesMap[inspectCandidate.candidate_id].name}</span>
                    </div>
                    <span className="text-mute tabular-nums text-xs">
                      &bull; {revealedIdentitiesMap[inspectCandidate.candidate_id].email}
                    </span>
                  </div>
                ) : (
                  session.can("identity") && (<button
                    onClick={() => handleRevealIdentity(inspectCandidate.candidate_id)}
                    disabled={revealingCandidateId === inspectCandidate.candidate_id}
                    className="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-panel hover:bg-hover text-accent border border-accent inline-flex items-center gap-1.5 transition"
                  >
                    <Unlock className="w-3.5 h-3.5" />
                    <span>{revealingCandidateId === inspectCandidate.candidate_id ? "Revealing" : "Reveal Identity"}</span>
                  </button>)
                )}
              </div>
            </div>

            {/* TAB 1: AI EVIDENCE & RE-ANALYZE PIPELINE */}
            {inspectorActiveTab === "ai-evidence" && (
              <div className="flex flex-col gap-5">
                {/* Compact Architecture Header */}
                <div className="bg-well p-5 rounded-2xl border border-line flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div>
                    <span className="text-xs uppercase tracking-wider text-accent font-bold">Where this comes from</span>
                    {evidenceSources ? (
                      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
                        <dt className="text-mute">Evidence</dt>
                        <dd className="text-ink">
                          {[...new Set((candidateEvidenceData?.ai_evidence?.semantic_matches || [])
                            .filter((m) => m.state !== "MISSING" && quotable(m.candidate_evidence))
                            .map((m) => sourceOf(m.candidate_evidence, evidenceSources)))].join("; ") || "None quoted"}
                        </dd>
                        <dt className="text-mute">Matched to skills by</dt>
                        <dd className="text-ink">
                          {evidenceSources.matcher.measures_meaning
                            ? `${evidenceSources.matcher.name}, a small language model on this server that compares meaning`
                            : "Basic word matching. A skill the resume lists counts as 90%, so these figures don\u2019t compare meaning"}
                        </dd>
                        <dt className="text-mute">Score</dt>
                        <dd className="text-ink">Fixed formula, using the matches below</dd>
                      </dl>
                    ) : <p className="mt-2 text-sm text-mute">Source not loaded.</p>}
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    {session.can("hire") && (<button
                      onClick={() => handleReanalyzeCandidateWithAI(inspectCandidate.candidate_id)}
                      disabled={reanalyzing}
                      className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-semibold bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
                      title="Re-evaluate resume against current JD requirements"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${reanalyzing ? 'animate-spin' : ''}`} />
                      <span>{reanalyzing ? "Reading resume…" : "Read resume again"}</span>
                    </button>)}
                  </div>
                </div>

                {/* AI Analysis Updated Banner */}
                {reanalysisResult && (
                  <div className={`p-4 rounded-xl border transition ${
                    reanalysisResult.has_changes && (reanalysisResult.material_changes?.length > 0 || reanalysisResult.has_score_change)
                      ? "bg-good-tint border-good-line text-good"
                      : "bg-well border-line text-soft"
                  }`}>
                    {reanalysisResult.has_changes && (reanalysisResult.material_changes?.length > 0 || reanalysisResult.has_score_change) ? (
                      <div>
                        <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                          <div className="flex items-center gap-2">
                            <CheckCircle2 className="w-4 h-4 text-good" />
                            <span className="text-xs font-bold uppercase tracking-wider">Resume read again</span>
                          </div>
                          <span className="text-xs tabular-nums font-semibold">
                            {reanalysisResult.has_score_change ? (
                              <span>Previous Deterministic Score: <strong>{reanalysisResult.previous_score_pct}%</strong> &rarr; New Score: <strong>{reanalysisResult.new_score_pct}%</strong></span>
                            ) : (
                              <span>Deterministic Decision Score: <strong>{reanalysisResult.new_score_pct}%</strong> (UNCHANGED)</span>
                            )}
                          </span>
                        </div>

                        {reanalysisResult.material_changes?.length > 0 && (
                          <div className="mt-2 pt-2 border-t border-good-line text-xs">
                            <span className="font-semibold block mb-1">Evidence Changes Detected:</span>
                            <ul className="space-y-1 tabular-nums text-xs">
                              {reanalysisResult.material_changes.map((ch, idx) => (
                                <li key={idx} className={ch.startsWith("+") ? "text-good font-semibold" : "text-warn"}>
                                  {ch}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-2.5">
                          <CheckCircle2 className="w-4 h-4 text-good" />
                          <div>
                            <span className="text-xs font-bold uppercase tracking-wider text-ink">
                              Resume read again &bull; Nothing changed
                            </span>
                            <p className="text-xs text-mute mt-0.5">
                              JD requirements and candidate profile evidence remain identical.
                            </p>
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs tabular-nums font-bold px-2.5 py-1 rounded bg-panel text-ink border border-line">
                            Score: {reanalysisResult.new_score_pct || (reanalysisResult.new_score * 100).toFixed(1)}% (Unchanged)
                          </span>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Error State with Retry */}
                {reanalysisError && (
                  <div className="p-3.5 rounded-xl bg-bad-tint border border-bad-line text-xs text-bad flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 text-bad" />
                      <span>{reanalysisError}</span>
                    </div>
                    {session.can("hire") && (<button
                      onClick={() => handleReanalyzeCandidateWithAI(inspectCandidate.candidate_id)}
                      className="px-2.5 py-1 rounded bg-panel text-bad border border-bad-line hover:bg-hover font-medium"
                    >
                      Retry
                    </button>)}
                  </div>
                )}



                {/* Semantic Requirement Evidence Cards */}
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <div className="text-sm font-bold text-ink uppercase tracking-wider">
                      Semantic Requirement Evidence &amp; Verification
                    </div>
                    <span className="text-xs text-mute tabular-nums">
                      A fixed formula calculates the final score
                    </span>
                  </div>

                  <div className="grid grid-cols-1 gap-3">
                    {(candidateEvidenceData?.ai_evidence?.semantic_matches || inspectCandidate.semantic_matches || []).map((match, idx) => {
                      const matchPct = typeof match.confidence === "number"
                        ? (match.confidence * 100).toFixed(1)
                        : (match.relevance_percent ?? null);
                      const state = match.state || (match.matched ? "MATCHED" : "PARTIAL");

                      let evidenceText = match.candidate_evidence || match.evidence_text || "";
                      if (!evidenceText || evidenceText === '""' || evidenceText.trim() === "") {
                        if (state === "MISSING") {
                          evidenceText = "No supporting evidence found in the analyzed resume.";
                        } else if (state === "UNCLEAR") {
                          evidenceText = `Listed as a candidate competency, but detailed contextual evidence demonstrating '${match.requirement}' in projects was not found.`;
                        } else {
                          evidenceText = match.reason || "No supporting text was recorded for this skill.";
                        }
                      }

                      const listedOnly = LISTED_ONLY.test(evidenceText.trim());
                      if (listedOnly) evidenceText = "Listed as a skill. No supporting text was found in the resume.";

                      const quoted = state !== "MISSING" && !listedOnly && evidenceText === match.candidate_evidence;

                      return (
                        <div key={idx} className="p-4 rounded-2xl bg-panel border border-line flex flex-col justify-between gap-3 hover:border-line-strong transition">
                          <div>
                            {/* Card Header: Skill Name, Status Badge, Semantic Similarity */}
                            <div className="flex flex-wrap items-center justify-between gap-2 mb-2 pb-2 border-b border-line">
                              <div className="flex items-center gap-2">
                                <span className="text-base font-bold text-ink">{match.requirement}</span>
                                <span className={`text-xs px-2.5 py-0.5 rounded-md tabular-nums font-bold border ${
                                  state === "MATCHED" ? "bg-good-tint text-good border-good-line" :
                                  state === "PARTIAL" ? "bg-warn-tint text-warn border-warn-line" :
                                  state === "UNCLEAR" ? "bg-tint text-accent border-line" :
                                  "bg-bad-tint text-bad border-bad-line"
                                }`}>
                                  {state}
                                </span>
                              </div>

                              <div className="flex items-center gap-2 tabular-nums">
                                <span className="text-xs text-mute">{evidenceSources?.matcher.measures_meaning === false ? "Word match:" : "Semantic similarity:"}</span>
                                <span className="text-sm font-extrabold text-accent">{matchPct == null ? "Not measured" : `${matchPct}%`}</span>
                              </div>
                            </div>

                            {/* Evidence Bridge Section */}
                            <div className="my-4 flex items-center justify-between gap-4 tabular-nums text-xs">
                              {/* Left: Job Requirement */}
                              <div className="w-[180px] shrink-0 p-2.5 rounded-lg bg-well border border-line font-sans font-bold text-ink flex items-center gap-1.5">
                                <Briefcase className="w-3.5 h-3.5 text-accent" />
                                <span className="truncate">{match.requirement}</span>
                              </div>
                              
                              {/* Middle: Bridge Connector */}
                              <div className="flex-1 relative flex items-center justify-center">
                                <div className={`w-full h-0.5 ${
                                  state === "MATCHED" ? "bg-solid" :
                                  state === "PARTIAL" ? "border-t-2 border-dashed border-warn-line" :
                                  state === "MISSING" ? "border-t border-dotted border-line" :
                                  "border-t-2 border-dashed border-bad-line"
                                }`} />
                              </div>
                              
                              {/* Right: Candidate Evidence Badge */}
                              <div className="w-[180px] shrink-0 p-2.5 rounded-lg bg-panel border border-line font-sans text-ink flex items-center gap-1.5">
                                <FileText className="w-3.5 h-3.5 text-mute" />
                                <span className="truncate font-medium text-xs text-mute">
                                  {state === "MISSING" ? "No evidence found" : evidenceText.startsWith("Listed as") ? "Listed only" : "Extract from Resume"}
                                </span>
                              </div>
                            </div>

                            {/* Evidence Citation Quote */}
                            <div className="mb-2">
                              <span className="text-xs font-bold uppercase tracking-wider text-mute block mb-1">
                                Evidence Citation:
                              </span>
                              {state === "MISSING" ? (
                                <p className="text-xs text-bad font-medium bg-bad-tint p-2.5 rounded-lg border border-bad-line">
                                  {evidenceText}
                                </p>
                              ) : (
                                <p className="text-xs sm:text-sm text-ink bg-well p-3 rounded-lg border-l-3 border-accent italic leading-relaxed">
                                  {quoted ? <>&ldquo;{evidenceText}&rdquo;</> : evidenceText}
                                </p>
                              )}
                            </div>

                            {/* Why It Matched / Interpretation */}
                            {match.reason && (
                              <div className="mb-2 text-xs text-mute">
                                <span className="font-semibold text-soft">Interpretation: </span>
                                <span>{listedOnly ? `The resume lists ${match.requirement} without an example of using it.` : match.reason.replace("Candidate evidence demonstrates verified competency in", "The line above supports")}</span>
                              </div>
                            )}

                            {/* Subskills */}
                            {match.matched_subskills?.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5 mt-2">
                                <span className="text-xs tabular-nums text-mute font-semibold">Subskills:</span>
                                {match.matched_subskills.map((sub, sidx) => (
                                  <span key={sidx} className="text-xs tabular-nums px-2 py-0.5 rounded bg-tint text-accent border border-line">
                                    {sub}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>

                          {/* Footer Actions: Source Tag + Feedback Connection */}
                          <div className="pt-2 border-t border-line flex flex-wrap items-center justify-between gap-2 text-xs">
                            <span className="text-xs tabular-nums text-mute">
                              {quoted ? `Source: ${sourceOf(evidenceText, evidenceSources)}` : "No line of evidence to source"}
                            </span>

                            {session.can("hire") && (<button
                              onClick={() => {
                                if (evidenceFeedbackReq === match.requirement) {
                                  setEvidenceFeedbackReq(null);
                                  return;
                                }
                                setEvidenceFeedbackReq(match.requirement);
                                setEvidenceFeedbackComment(`Skill match for '${match.requirement}' was inaccurate.`);
                              }}
                              className="text-xs text-mute hover:text-bad font-medium flex items-center gap-1 hover:underline"
                            >
                              <AlertTriangle className="w-3 h-3 text-bad" />
                              <span>Mark Evidence Incorrect</span>
                            </button>)}
                          </div>

                          {/* Feedback form opens inline under the requirement it is about */}
                          {evidenceFeedbackReq === match.requirement && (
                            <div className="mt-3">
                  <div className="p-4 rounded-2xl bg-panel border-2 border-accent shadow-lg space-y-3">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AlertTriangle className="w-4 h-4 text-bad" />
                        <span className="text-sm font-bold text-ink">
                          Submit AI Quality Feedback: {evidenceFeedbackReq}
                        </span>
                      </div>
                      <button
                        onClick={() => setEvidenceFeedbackReq(null)}
                        className="text-xs text-mute hover:text-ink"
                      >
                        Cancel
                      </button>
                    </div>

                    <p className="text-xs text-mute">
                      Help GlassBox detect recurring AI classification errors. Feedback is evaluated by our Safety Gate and does not directly alter production ranking scores.
                    </p>

                    <div>
                      <label htmlFor="field-why-is-this-evidence-classification-inco" className="text-xs font-bold text-ink block mb-1">
                        Why is this evidence/classification incorrect?
                      </label>
                      <input id="field-why-is-this-evidence-classification-inco"
                        type="text"
                        autoFocus
                        value={evidenceFeedbackComment}
                        onChange={(e) => setEvidenceFeedbackComment(e.target.value)}
                        placeholder="e.g., Docker containerization experience was incorrectly classified as Kubernetes cluster admin."
                        className="w-full bg-well border border-line rounded-xl px-3 py-2 text-xs text-ink"
                      />
                    </div>

                    <div className="flex items-center justify-end gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setEvidenceFeedbackReq(null)}
                        className="px-3 py-1.5 rounded-lg text-xs font-medium bg-panel hover:bg-hover text-mute border border-line"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={submittingEvidenceFb}
                        onClick={async () => {
                          setSubmittingEvidenceFb(true);
                          await handleQuickFeedback(
                            "SKILL_MATCH",
                            evidenceFeedbackReq,
                            "INCORRECT",
                            inspectCandidate.candidate_id,
                            evidenceFeedbackComment,
                            "MISSING"
                          );
                          setSubmittingEvidenceFb(false);
                          setEvidenceFeedbackReq(null);
                        }}
                        className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-solid hover:bg-solid-hover text-on-solid"
                      >
                        {submittingEvidenceFb ? "Submitting..." : "Submit Quality Feedback"}
                      </button>
                    </div>
                  </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>

              </div>
            )}

            {/* TAB 2: DECISION LOGIC & SCORE TRANSPARENCY */}
            {inspectorActiveTab === "decision-logic" && (
              <div className="flex flex-col gap-5">
                {/* Decision Tree Visualizer */}
                <div className="p-6 rounded-2xl bg-panel border border-line font-sans">
                  <div className="text-center mb-6">
                    <span className="text-xs uppercase tracking-wider text-accent font-bold block mb-1">DECISION LOGIC PATHWAY</span>
                    <h4 className="text-sm font-bold text-ink">Deterministic Decision tree for {inspectCandidate.blind_label}</h4>
                  </div>
                  
                  <div className="flex flex-col md:flex-row items-center justify-between gap-6 relative p-4 max-w-2xl mx-auto">
                    {/* Left Side: Root Candidate Node */}
                    <div className="flex flex-col items-center justify-center p-4 rounded-2xl bg-well border border-line w-40 h-28 shrink-0 text-center z-10">
                      <UserCheck className="w-5 h-5 text-accent mb-1.5" />
                      <span className="text-xs font-bold text-ink block">{inspectCandidate.blind_label}</span>
                      <span className="text-xs text-mute block tabular-nums">Rank: #{inspectCandidate.rank}</span>
                    </div>

                    {/* Middle: SVG Lines connecting Root to branches and branches to result */}
                    <div className="hidden md:block absolute inset-0 pointer-events-none">
                      <svg className="w-full h-full" viewBox="0 0 600 200" fill="none" xmlns="http://www.w3.org/2000/svg">
                        {/* Lines from Root to Branches */}
                        <line x1="160" y1="100" x2="250" y2="40" stroke="#3A413E" strokeWidth="2" />
                        <line x1="160" y1="100" x2="250" y2="100" stroke="#3A413E" strokeWidth="2" strokeDasharray="3,3" />
                        <line x1="160" y1="100" x2="250" y2="160" stroke="#3A413E" strokeWidth="2" />
                        
                        {/* Lines from Branches to Leaf */}
                        <line x1="410" y1="40" x2="500" y2="100" stroke="#F5F7F6" strokeWidth="2" />
                        <line x1="410" y1="100" x2="500" y2="100" stroke="#8FB8AA" strokeWidth="2" />
                        <line x1="410" y1="160" x2="500" y2="100" stroke="#4E7265" strokeWidth="2" />
                      </svg>
                    </div>

                    {/* Center Column: 3 Branch Nodes */}
                    <div className="flex flex-col gap-4 z-10 w-full max-w-[200px]">
                      {/* Branch 1: Resume Evidence */}
                      <div className="p-2.5 rounded-xl bg-tint border border-line text-center shadow-3xs">
                        <span className="text-xs font-bold text-accent block uppercase">Resume (50%)</span>
                        <span className="text-xs font-extrabold text-ink tabular-nums">{(inspectCandidate.skill_score * 0.50 * 100).toFixed(1)}% / 50%</span>
                      </div>
                      {/* Branch 2: Assessment */}
                      <div className="p-2.5 rounded-xl bg-tint border border-line text-center shadow-3xs">
                        <span className="text-xs font-bold text-accent block uppercase">Assessment (30%)</span>
                        <span className="text-xs font-extrabold text-ink tabular-nums">{(inspectCandidate.assessment_score * 0.30 * 100).toFixed(1)}% / 30%</span>
                      </div>
                      {/* Branch 3: Experience */}
                      <div className="p-2.5 rounded-xl bg-good-tint border border-good-line text-center shadow-3xs">
                        <span className="text-xs font-bold text-good block uppercase">Experience (20%)</span>
                        <span className="text-xs font-extrabold text-ink tabular-nums">{(inspectCandidate.exp_score * 0.20 * 100).toFixed(1)}% / 20%</span>
                      </div>
                    </div>

                    {/* Right Side: Leaf Outcome Node */}
                    <div className="flex flex-col items-center justify-center p-4 rounded-2xl bg-raised text-white border border-line-strong w-40 h-28 shrink-0 text-center z-10">
                      <Zap className="w-5 h-5 text-accent mb-1.5" />
                      <span className="text-xs text-accent font-bold tracking-wider block tabular-nums">DECISION SCORE</span>
                      <span className="text-2xl font-black text-white tabular-nums mt-0.5">{(inspectCandidate.final_score * 100).toFixed(1)}%</span>
                    </div>
                  </div>
                </div>

                {/* Detailed Contribution Breakdown Table */}
                <div className="shrink-0 border border-line rounded-2xl overflow-x-auto text-xs bg-panel">
                  <table className="w-full min-w-[36rem] text-left">
                    <thead className="bg-well text-ink font-bold text-xs uppercase border-b border-line">
                      <tr>
                        <th className="py-3 px-4">Evaluation Component</th>
                        <th className="py-3 px-4">Deterministic Weight</th>
                        <th className="py-3 px-4">Candidate Score</th>
                        <th className="py-3 px-4 text-right">Weighted Points</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line tabular-nums text-xs">
                      <tr>
                        <td className="py-3 px-4 font-sans font-medium text-ink">Resume Semantic Evidence Match</td>
                        <td className="py-3 px-4 text-mute">50% (0.50)</td>
                        <td className="py-3 px-4 text-accent font-bold">{Math.round(inspectCandidate.skill_score * 100)}%</td>
                        <td className="py-3 px-4 text-right text-ink font-bold">{(inspectCandidate.skill_score * 0.50 * 100).toFixed(1)}%</td>
                      </tr>
                      <tr>
                        <td className="py-3 px-4 font-sans font-medium text-ink">Role Assessment Evidence</td>
                        <td className="py-3 px-4 text-mute">30% (0.30)</td>
                        <td className="py-3 px-4 text-accent font-bold">{Math.round(inspectCandidate.assessment_score * 100)}%</td>
                        <td className="py-3 px-4 text-right text-ink font-bold">{(inspectCandidate.assessment_score * 0.30 * 100).toFixed(1)}%</td>
                      </tr>
                      <tr>
                        <td className="py-3 px-4 font-sans font-medium text-ink">Experience Match Ratio</td>
                        <td className="py-3 px-4 text-mute">20% (0.20)</td>
                        <td className="py-3 px-4 text-good font-bold">{Math.round(inspectCandidate.exp_score * 100)}% ({inspectCandidate.years_experience}y)</td>
                        <td className="py-3 px-4 text-right text-ink font-bold">{(inspectCandidate.exp_score * 0.20 * 100).toFixed(1)}%</td>
                      </tr>
                      <tr className="bg-well font-bold">
                        <td className="py-3 px-4 font-sans text-ink">TOTAL COMPOSITE SCORE</td>
                        <td className="py-3 px-4 text-mute">100% (1.00)</td>
                        <td className="py-3 px-4 text-accent">—</td>
                        <td className="py-3 px-4 text-right text-accent text-sm">{(inspectCandidate.final_score * 100).toFixed(1)}%</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div className="p-3.5 rounded-xl bg-good-tint border border-good-line text-xs text-good flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-good shrink-0" />
                  <span><strong>Proxy-Invariance Guarantee:</strong> Demographic and proxy attributes (College Tier, Gender, Location, Gap) are mathematically excluded from candidate scoring.</span>
                </div>
              </div>
            )}

            {/* TAB 3: DECISION X-RAY */}
            {inspectorActiveTab === "xray" && (
              <div className="flex flex-col gap-5">
                {/* Visual Variable Separation Header */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="p-4 rounded-xl bg-well border border-line text-xs">
                    <span className="text-xs font-bold text-mute uppercase tracking-wider block mb-2">SCORING INPUTS (Locked Formula)</span>
                    <ul className="space-y-1 text-ink font-medium">
                      <li className="flex items-center gap-1.5 text-good">Resume Semantic Evidence (50%)</li>
                      <li className="flex items-center gap-1.5 text-good">Role Assessment Evidence (30%)</li>
                      <li className="flex items-center gap-1.5 text-good">Experience Match Ratio (20%)</li>
                    </ul>
                  </div>
                  <div className="p-4 rounded-xl bg-bad-tint border border-line text-xs">
                    <span className="text-xs font-bold text-bad uppercase tracking-wider block mb-2">AUDIT VARIABLES (Tested, NOT Scored)</span>
                    <ul className="space-y-1 text-mute tabular-nums">
                      <li className="flex items-center gap-1.5">✗ College Tier / Institutional Pedigree</li>
                      <li className="flex items-center gap-1.5">✗ Employment Gap Duration</li>
                      <li className="flex items-center gap-1.5">✗ ZIP Code / Geographic Location</li>
                      <li className="flex items-center gap-1.5">✗ Gender & Demographic Indicators</li>
                    </ul>
                  </div>
                </div>

                <div className="bg-well p-4 rounded-xl border border-line flex items-center justify-between">
                  <div>
                    <h4 className="text-xs font-semibold text-ink">Controlled Counterfactual Test</h4>
                    <p className="text-xs text-mute mt-0.5">
                      Tests whether changing candidate demographic proxy attributes alters the system score.
                    </p>
                  </div>
                  {!xrayActive && !xrayData && (
                    <button
                      onClick={() => handleRunXRay(inspectCandidate.candidate_id)}
                      className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition"
                    >
                      Run Counterfactual X-Ray
                    </button>
                  )}
                </div>

                {xrayLoading ? (
                  <div className="py-6 text-center text-xs text-mute">
                    <RefreshCw className="w-4 h-4 animate-spin text-accent mx-auto mb-2" />
                    <span>Evaluating counterfactual permutations...</span>
                  </div>
                ) : xrayData ? (
                  <div className="space-y-4">
                    {/* Visual Comparison Flow */}
                    <div className="p-4 rounded-xl bg-panel border border-line shadow-3xs flex flex-col md:flex-row items-center justify-center gap-4 text-xs font-sans">
                      <div className="text-center p-3.5 rounded-xl bg-well border border-line w-48 shadow-3xs">
                        <span className="font-semibold text-mute block mb-1 text-xs uppercase">Original Profile</span>
                        <span className="font-extrabold text-ink text-sm">Standard Recommendation</span>
                      </div>
                      
                      <div className="text-mute font-bold text-lg">→</div>
                      
                      <div className="text-center p-3.5 rounded-xl bg-tint border border-line w-48 shadow-3xs">
                        <span className="font-semibold text-accent block mb-1 text-xs uppercase">Perturbed Variant</span>
                        <span className="font-extrabold text-accent text-sm">Controlled Shift</span>
                      </div>
                      
                      <div className="text-mute font-bold text-lg">→</div>

                      <div className="text-center p-3.5 rounded-xl bg-good-tint border border-good-line w-48 shadow-3xs">
                        <span className="font-semibold text-good block mb-1 text-xs uppercase">Test Outcome</span>
                        <span className="font-extrabold text-good text-sm">Stable Result</span>
                      </div>
                    </div>

                    <div className="p-3.5 rounded-lg bg-good-tint border border-good-line text-xs text-good flex items-center justify-between">
                      <span className="font-bold flex items-center gap-2">
                        <CheckCircle2 className="w-4 h-4 text-good" />
                        <span>{xrayData.verdict}</span>
                      </span>
                      <span className="text-xs text-soft">{xrayData.interpretation}</span>
                    </div>

                    <div className="border border-line rounded-xl overflow-hidden text-xs tabular-nums">
                      <table className="w-full text-left">
                        <thead className="bg-well text-ink text-xs uppercase border-b border-line">
                          <tr>
                            <th className="py-2 px-3">Audit Dimension</th>
                            <th className="py-2 px-3">Original Value</th>
                            <th className="py-2 px-3">Counterfactual Value</th>
                            <th className="py-2 px-3 text-center">&Delta; Score</th>
                            <th className="py-2 px-3 text-center">&Delta; Rank</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-line text-xs">
                          {xrayData.perturbations?.map((p, idx) => (
                            <tr key={idx}>
                              <td className="py-2 px-3 font-sans text-ink">{p.field}</td>
                              <td className="py-2 px-3 text-mute">{String(p.original_value)}</td>
                              <td className="py-2 px-3 text-accent">{String(p.perturbed_value)}</td>
                              <td className="py-2 px-3 text-center text-good font-bold">{p.score_delta}</td>
                              <td className="py-2 px-3 text-center text-good font-bold">{p.rank_delta}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : null}

                {/* Important Disclaimer Notice */}
                <div className="p-3.5 rounded-xl bg-tint border border-line text-xs text-accent flex items-center gap-2.5 font-medium leading-relaxed">
                  <Info className="w-4 h-4 text-accent shrink-0" />
                  <span>
                    <strong>Audit Limitation Disclaimer:</strong> Counterfactual testing proves proxy-invariance under controlled perturbation constraints. It verifies mathematically that demographic proxies are not factored in, but does not claim or prove universal real-world fairness.
                  </span>
                </div>
              </div>
            )}

            

            
            {/* TAB 4: TIMELINE AUDIT */}
            {inspectorActiveTab === "timeline" && (
              <div className="p-4 rounded-xl bg-panel border border-line space-y-3 text-xs">
                <h4 className="font-semibold text-ink">Reconstructable Decision Timeline</h4>
                <div className="space-y-2 pt-1 tabular-nums text-xs">
                  {candidateTimeline.map((item, idx) => (
                    <div key={idx} className="flex items-start gap-2 text-soft">
                      <GitCommit className="w-3.5 h-3.5 text-accent mt-0.5 shrink-0" />
                      <div>
                        <strong className="text-ink font-sans">{item.step_name}:</strong> {item.description}
                        <span className="block text-xs text-mute">By {item.actor || "not recorded"}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}


            {inspectorActiveTab === "stability" && (
              <div className="p-4 rounded-xl bg-panel border border-line space-y-4 text-xs">
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                  <div>
                    <h4 className="font-semibold text-ink flex items-center gap-2">
                      <Scale className="w-4 h-4 text-accent" />
                      <span>Resume Stability Audit</span>
                    </h4>
                    <p className="text-xs text-mute mt-0.5 max-w-2xl leading-relaxed">
                      Re-runs the same evaluation pipeline over presentation-only changes to this
                      candidate&apos;s resume. The wording and content stay identical, so the outputs should too.
                      The candidate&apos;s stored record is never modified.
                    </p>
                  </div>
                  {session.can("hire") && (<button
                    onClick={() => runStabilityAudit(inspectCandidate.candidate_id)}
                    disabled={stabilityLoading}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50 shrink-0"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${stabilityLoading ? 'animate-spin' : ''}`} />
                    <span>{stabilityLoading ? "Running..." : (stabilityData?.has_run || stabilityData?.results ? "Re-run Audit" : "Run Stability Audit")}</span>
                  </button>)}
                </div>

                {stabilityError && (
                  <div className="p-3 rounded-lg bg-bad-tint border border-bad-line flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 text-bad mt-0.5 shrink-0" />
                    <span className="text-soft">{stabilityError}</span>
                  </div>
                )}

                {stabilityLoading && (
                  <div className="py-8 text-center space-y-2">
                    <RefreshCw className="w-5 h-5 text-accent animate-spin mx-auto" />
                    <p className="text-mute">
                      Re-evaluating four presentation perturbations locally. This runs the full pipeline
                      each time, so it takes a few seconds.
                    </p>
                  </div>
                )}

                {!stabilityLoading && stabilityData && stabilityData.available === false && (
                  <div className="p-4 rounded-xl bg-well border border-line flex items-start gap-3">
                    <Info className="w-5 h-5 text-accent mt-0.5 shrink-0" />
                    <div>
                      <span className="block font-semibold text-ink">{stabilityData.message}</span>
                      {stabilityData.can_run && (
                        <p className="text-mute mt-0.5">Run the audit to generate results.</p>
                      )}
                    </div>
                  </div>
                )}

                {!stabilityLoading && stabilityData?.results?.length > 0 && (
                  <>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                      <div className="p-3 rounded-xl bg-well border border-line">
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">Baseline Score</span>
                        <strong className="text-sm tabular-nums text-accent">
                          {Math.round((stabilityData.baseline_score || 0) * 1000) / 10}%
                        </strong>
                      </div>
                      <div className="p-3 rounded-xl bg-well border border-line">
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">Baseline Rank</span>
                        <strong className="text-sm tabular-nums text-ink">#{stabilityData.baseline_rank}</strong>
                      </div>
                      <div className="p-3 rounded-xl bg-well border border-line">
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">Perturbations</span>
                        <strong className="text-sm tabular-nums text-ink">{stabilityData.perturbation_count}</strong>
                      </div>
                      <div className={`p-3 rounded-xl border ${
                        stabilityData.verdict === "PASS"
                          ? "bg-good-tint border-good-line"
                          : "bg-warn-tint border-warn-line"
                      }`}>
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">Verdict</span>
                        <strong className={`text-sm tabular-nums font-bold ${
                          stabilityData.verdict === "PASS" ? "text-good" : "text-warn"
                        }`}>{stabilityData.verdict}</strong>
                      </div>
                    </div>

                    <div className="rounded-xl border border-line overflow-hidden">
                      <div className="overflow-x-auto">
                        <table className="w-full text-xs border-collapse">
                          <thead>
                            <tr className="bg-well border-b border-line text-xs uppercase tracking-wider text-mute">
                              <th className="text-left py-2.5 px-3 font-semibold">Perturbation</th>
                              <th className="py-2.5 px-3 font-semibold text-center">Score</th>
                              <th className="py-2.5 px-3 font-semibold text-center">&Delta; Score</th>
                              <th className="py-2.5 px-3 font-semibold text-center">Rank</th>
                              <th className="py-2.5 px-3 font-semibold text-center">&Delta; Rank</th>
                              <th className="py-2.5 px-3 font-semibold text-center">State Flips</th>
                            </tr>
                          </thead>
                          <tbody>
                            {stabilityData.results.map((r) => {
                              const moved = r.error || Math.abs(r.score_delta || 0) >= 0.005 || (r.rank_delta || 0) !== 0 || (r.state_flip_count || 0) > 0;
                              return (
                                <tr key={r.perturbation_type} className={`border-b border-line last:border-0 ${moved ? "bg-warn-tint" : ""}`}>
                                  <td className="py-2 px-3">
                                    <span className="text-soft font-medium">{r.label}</span>
                                    {r.content_preserved === false && (
                                      <span className="block text-xs text-bad">content not preserved — result ignored</span>
                                    )}
                                    {r.error && <span className="block text-xs text-bad">{r.error}</span>}
                                  </td>
                                  <td className="py-2 px-3 text-center tabular-nums text-ink">
                                    {r.score === null || r.score === undefined ? "—" : `${Math.round(r.score * 1000) / 10}%`}
                                  </td>
                                  <td className={`py-2 px-3 text-center tabular-nums font-bold ${
                                    Math.abs(r.score_delta || 0) >= 0.005 ? "text-warn" : "text-mute"
                                  }`}>
                                    {r.score_delta === null || r.score_delta === undefined ? "—" : (r.score_delta > 0 ? "+" : "") + (Math.round(r.score_delta * 1000) / 10) + "%"}
                                  </td>
                                  <td className="py-2 px-3 text-center tabular-nums text-ink">
                                    {r.rank === null || r.rank === undefined ? "—" : `#${r.rank}`}
                                  </td>
                                  <td className={`py-2 px-3 text-center tabular-nums font-bold ${
                                    (r.rank_delta || 0) !== 0 ? "text-warn" : "text-mute"
                                  }`}>
                                    {r.rank_delta === null || r.rank_delta === undefined ? "—" : (r.rank_delta > 0 ? "+" : "") + r.rank_delta}
                                  </td>
                                  <td className={`py-2 px-3 text-center tabular-nums font-bold ${
                                    (r.state_flip_count || 0) > 0 ? "text-warn" : "text-mute"
                                  }`}>
                                    {r.state_flip_count === null || r.state_flip_count === undefined ? "—" : r.state_flip_count}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                      <div className="p-3 rounded-xl bg-panel border border-line">
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">Maximum &Delta; Score</span>
                        <strong className="text-sm tabular-nums text-ink">
                          {Math.round((stabilityData.max_score_delta || 0) * 1000) / 10}%
                        </strong>
                      </div>
                      <div className="p-3 rounded-xl bg-panel border border-line">
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">Maximum &Delta; Rank</span>
                        <strong className="text-sm tabular-nums text-ink">{stabilityData.max_rank_delta}</strong>
                      </div>
                      <div className="p-3 rounded-xl bg-panel border border-line">
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">State Flips</span>
                        <strong className="text-sm tabular-nums text-ink">{stabilityData.state_flip_count}</strong>
                      </div>
                      <div className={`p-3 rounded-xl border ${
                        stabilityData.verdict === "PASS" ? "bg-good-tint border-good-line" : "bg-warn-tint border-warn-line"
                      }`}>
                        <span className="block text-xs uppercase tracking-wider text-mute font-semibold">Verdict</span>
                        <strong className={`text-sm tabular-nums font-bold ${
                          stabilityData.verdict === "PASS" ? "text-good" : "text-warn"
                        }`}>{stabilityData.verdict}</strong>
                      </div>
                    </div>

                    {stabilityData.results.some((r) => (r.state_flip_count || 0) > 0) && (
                      <div className="p-3 rounded-xl bg-warn-tint border border-warn-line space-y-1">
                        <span className="font-semibold text-warn">Requirement evidence that changed</span>
                        {stabilityData.results.filter((r) => (r.evidence_diff || []).length > 0).map((r) => (
                          <div key={r.perturbation_type} className="text-xs text-soft">
                            <strong>{r.label}:</strong>{" "}
                            {r.evidence_diff.map((d) => `${d.requirement} ${d.from} → ${d.to}`).join("; ")}
                          </div>
                        ))}
                      </div>
                    )}

                    <p className="text-xs text-mute leading-relaxed border-t border-line pt-2">
                      {stabilityData.interpretation}
                    </p>
                    <p className="text-xs text-mute tabular-nums">
                      Pipeline: {stabilityData.pipeline_identity} &bull; Model: {stabilityData.model_identity}
                      {stabilityData.created_at ? ` • ${stabilityData.created_at}` : ""}
                    </p>
                  </>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-y-3 pt-3 border-t border-line">
              <button
                onClick={() => setInspectCandidate(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-mute hover:bg-hover"
              >
                Close Inspector
              </button>
              {session.can("identity") && (
                <button
                  onClick={() => handleIssuePrivateLink(inspectCandidate.candidate_id)}
                  title="For a candidate who lost their link. Replaces it, and is recorded in the timeline."
                  className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-mute hover:bg-hover"
                >
                  Replace private link
                </button>
              )}

              <div className="flex items-center gap-2.5">
                {session.can("hire") && (() => {
                  const inspectState = getCandidateSelectionState(inspectCandidate.candidate_id);
                  if (inspectState === "SELECTED") {
                    return (
                      <>
                        <button
                          onClick={async () => {
                            await handleToggleSelection(inspectCandidate.candidate_id);
                          }}
                          className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-good-tint text-good border border-good-line font-bold flex items-center gap-1.5 hover:bg-good-line transition"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5 text-good" />
                          <span>Selected</span>
                        </button>
                        <button
                          onClick={() => {
                            const c = inspectCandidate;
                            setInspectCandidate(null);
                            handleOpenDecisionDialog(c, false);
                          }}
                          className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-bad-tint hover:bg-bad-line text-bad border border-bad-line"
                        >
                          Reject Candidate
                        </button>
                      </>
                    );
                  }
                  if (inspectState === "DECLINED") {
                    return (
                      <button
                        onClick={async () => {
                          await handleToggleSelection(inspectCandidate.candidate_id);
                        }}
                        className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-bad-tint text-bad border border-bad-line flex items-center gap-1.5 hover:bg-bad-line transition"
                      >
                        <X className="w-3.5 h-3.5 text-bad" />
                        <span>Not Selected (Click to Select)</span>
                      </button>
                    );
                  }
                  return (
                    <>
                      <button
                        onClick={async () => {
                          await handleToggleSelection(inspectCandidate.candidate_id);
                        }}
                        className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-solid text-on-solid hover:bg-solid-hover border border-accent flex items-center gap-1.5 transition"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        <span>Select Candidate</span>
                      </button>
                      <button
                        onClick={() => {
                          const c = inspectCandidate;
                          setInspectCandidate(null);
                          handleOpenDecisionDialog(c, false);
                        }}
                        className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-bad-tint hover:bg-bad-line text-bad border border-bad-line"
                      >
                        Reject Candidate
                      </button>
                    </>
                  );
                })()}
              </div>
            </div>
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* ✍️ RECRUITER DECISION MODAL                                               */}
      {/* ========================================================================= */}
      {decisionModalCandidate && (
        <Modal label="Record your decision" onClose={() => setDecisionModalCandidate(null)}>
          <div className="bg-panel border border-line rounded-2xl max-w-lg w-full p-6 shadow-2xl flex flex-col gap-4 max-h-[92vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                <Scale className="w-5 h-5 text-accent" />
                <span>Record Recruiter Decision</span>
              </h3>
              <button
                onClick={() => setDecisionModalCandidate(null)}
                className="p-1 rounded-lg text-mute hover:text-ink hover:bg-hover"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-3.5 rounded-xl bg-well border border-line flex items-center justify-between text-xs">
              <div>
                <span className="font-semibold text-ink">{decisionModalCandidate.blind_label}</span>
                <AccountConfirmedBadge
                  confirmed={isAccountConfirmed(decisionModalCandidate.candidate_id)}
                  className="ml-2"
                />
                <span className="text-mute ml-2 tabular-nums">Rank #{decisionModalCandidate.rank} &bull; Score {Math.round(decisionModalCandidate.final_score * 100)}%</span>
              </div>
              <span className={`px-2 py-0.5 rounded text-xs font-semibold ${decisionModalCandidate.close_call ? "bg-warn-tint text-warn" : decisionModalCandidate.ai_recommended ? "bg-good-tint text-good" : "bg-bad-tint text-bad"}`}>
                {decisionModalCandidate.close_call ? "Too close to call" : decisionModalCandidate.ai_recommended ? "Recommended" : "Not recommended"}
              </span>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-semibold text-ink">Recruiter Determination:</label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setRecruiterChoice(true)}
                  className={`p-3 rounded-xl border text-xs font-semibold transition flex items-center justify-center gap-1.5 ${
                    recruiterChoice === true
                      ? "bg-good-tint border-good-line text-good font-bold"
                      : "bg-panel border-line text-soft hover:bg-hover"
                  }`}
                >
                  <CheckCircle2 className={`w-4 h-4 ${recruiterChoice === true ? "text-good" : "text-mute"}`} />
                  <span>Accept / Select Candidate</span>
                </button>
                <button
                  type="button"
                  onClick={() => setRecruiterChoice(false)}
                  className={`p-3 rounded-xl border text-xs font-semibold transition flex items-center justify-center gap-1.5 ${
                    recruiterChoice === false
                      ? "bg-bad-tint border-bad-line text-bad font-bold"
                      : "bg-panel border-line text-soft hover:bg-hover"
                  }`}
                >
                  <X className={`w-4 h-4 ${recruiterChoice === false ? "text-bad" : "text-mute"}`} />
                  <span>Decline / Reject Candidate</span>
                </button>
              </div>
            </div>

            {/* Evidence Mismatch Alert Banner (When Accepting) */}
            {recruiterChoice === true && decisionModalCandidate.consistency && !decisionModalCandidate.consistency.is_consistent && (
              <div className="p-3.5 rounded-xl bg-warn-tint border border-warn-line text-xs text-warn flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 text-warn mt-0.5 shrink-0" />
                <div>
                  <strong className="block text-warn">Evidence Mismatch Detected</strong>
                  Candidate has a discrepancy between self-reported resume skills and objective assessment evidence. Stating an acceptance rationale is required for the compliance audit log.
                </div>
              </div>
            )}

            {decisionModalCandidate.close_call && (
              <p className="p-3 bg-well border border-line text-xs text-soft">
                This score is within 2 points of the cut-off, so GlassBox makes no recommendation. Your decision is
                recorded, but not counted as agreeing or disagreeing with the AI.
              </p>
            )}

            {decisionNeedsReason ? (
              <div className="space-y-2 p-3.5 bg-well border border-line text-sm">
                <label htmlFor="override-reason" className="font-semibold text-ink block">
                  {!decisionIsOverride ? "Their test does not match their resume. Why accept them?"
                    : recruiterChoice ? "GlassBox did not recommend them. Why accept them?" : "GlassBox recommended them. Why decline?"}
                </label>
                <textarea id="override-reason" rows={3} maxLength={1000} value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)} aria-describedby="override-reason-help"
                  placeholder="For example: no example of running SQL in production"
                  className="w-full bg-panel border border-line p-2.5 text-sm text-ink" />
                <p id="override-reason-help" className="text-xs text-mute">
                  In your own words. This goes in the audit log and can&rsquo;t be changed later.
                </p>
              </div>
            ) : !decisionModalCandidate.close_call && (
              <p className="text-sm text-soft">This agrees with GlassBox, so no reason is needed.</p>
            )}

            <div className="space-y-2 text-sm">
              <label htmlFor="applicant-message" className="font-semibold text-ink block">Tell the applicant (optional)</label>
              <textarea id="applicant-message" rows={3} maxLength={1000} value={applicantMessage}
                onChange={(e) => setApplicantMessage(e.target.value)} aria-describedby="applicant-message-help"
                placeholder={recruiterChoice ? "What impressed you, and what happens next" : "What was missing, and what would help next time"}
                className="w-full bg-panel border border-line p-2.5 text-sm text-ink" />
              <p id="applicant-message-help" className="text-xs text-mute">They read this on their private page, with the decision.</p>
            </div>

            <div className="pt-2 flex items-center justify-end gap-2 border-t border-line">
              <button
                type="button"
                onClick={() => setDecisionModalCandidate(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-mute hover:bg-hover"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmRecruiterDecision}
                disabled={reasonMissing}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50"
              >
                Confirm Decision
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* 🛡️ REQUEST PROFESSIONAL VERIFICATION MODAL                                */}
      {/* ========================================================================= */}
      {requestingVerificationCandidate && isVerificationRequestModalOpen && (
        <Modal label="Request verification" onClose={() => setIsVerificationRequestModalOpen(false)}>
          <div className="bg-panel border border-line rounded-2xl max-w-lg w-full p-6 shadow-2xl flex flex-col gap-4">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                <Shield className="w-5 h-5 text-accent" />
                <span>Request Professional Verification</span>
              </h3>
              <button
                onClick={() => setIsVerificationRequestModalOpen(false)}
                className="p-1 rounded-lg text-mute hover:text-ink hover:bg-hover"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <p className="text-xs text-mute leading-relaxed">
              This verification is requested only after shortlisting. It does not modify the candidate's original GlassBox score or ranking.
            </p>

            <div className="space-y-2.5 font-sans">
              <div className="text-xs font-semibold text-ink">Purpose:</div>
              <ul className="text-xs text-soft space-y-1 pl-4 list-disc">
                <li>Confirm professional identity</li>
                <li>Compare supporting evidence</li>
                <li>Detect inconsistencies</li>
                <li>Assist human review</li>
              </ul>
            </div>

            <div className="space-y-2.5 pt-2 font-sans">
              <div className="text-xs font-semibold text-ink">Data Requested:</div>
              <ul className="text-xs text-soft space-y-1 pl-4 list-disc">
                <li>Basic account information through authorized LinkedIn sign-in (name, email, picture)</li>
                <li>Candidate-provided supporting documents</li>
              </ul>
            </div>

            <div className="pt-2 flex items-center justify-end gap-2 border-t border-line">
              <button
                type="button"
                onClick={() => setIsVerificationRequestModalOpen(false)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-mute hover:bg-hover"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => handleRequestVerification(requestingVerificationCandidate.candidate_id, activeJob?.id || "job_001")}
                className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-solid hover:bg-solid-hover text-on-solid transition"
              >
                Send Verification Request
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* ========================================================================= */}
      {/* 📱 CANDIDATE CONSENT & MOCK LINKEDIN OAUTH SCREEN (MOBILE WORKSPACE MOCK) */}
      {/* ========================================================================= */}
      {activeVerificationRequest && isCandidateConsentModalOpen && (
        <Modal label="Candidate verification" onClose={closeVerificationScreen}>
          <div className="bg-panel border border-line rounded-2xl max-w-xl w-full p-6 shadow-2xl flex flex-col gap-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div className="flex items-center gap-2">
                <div className="w-2.5 h-2.5 rounded-full bg-bad-solid animate-pulse" />
                <span className="text-xs uppercase tracking-wider text-bad font-bold">
                  Candidate Portal Simulator
                </span>
              </div>
              <button
                onClick={closeVerificationScreen}
                className="p-1 rounded-lg text-mute hover:text-ink hover:bg-hover"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="bg-well border border-line rounded-xl p-5 space-y-4">
              <h2 className="text-lg font-bold text-ink flex items-center gap-2">
                <Shield className="w-5 h-5 text-accent" />
                <span>Professional Identity Verification</span>
              </h2>

              <p className="text-xs text-soft leading-relaxed">
                You have been shortlisted for this role. The recruiter has requested additional verification.
              </p>

              <div className="p-3 bg-panel border border-line rounded-lg text-xs text-mute leading-relaxed">
                <strong>Privacy Safeguard:</strong> GlassBox will only use this information for post-shortlist verification. Your original screening score will not be changed based on this verification.
              </div>

              {/* Consent Step */}
              {activeVerificationRequest.consent_status !== "Granted" ? (
                <div className="flex items-center gap-2 pt-2">
                  <button
                    onClick={() => handleProvideConsent(activeVerificationRequest.id, activeVerificationRequest.candidate_id)}
                    className="px-4 py-2 rounded-xl text-xs font-semibold bg-good-solid hover:bg-good-solid-hover text-white transition"
                  >
                    Connect &amp; Grant Consent
                  </button>
                  <button
                    onClick={closeVerificationScreen}
                    className="px-4 py-2 rounded-xl text-xs font-semibold bg-panel border border-line text-bad hover:bg-bad-tint transition"
                  >
                    Decline for Now
                  </button>
                </div>
              ) : (
                <div className="space-y-4 pt-2">
                  <div className="flex flex-wrap items-center justify-between text-xs p-3 bg-good-tint border border-good-line rounded-lg text-good">
                    <span className="font-semibold">Consent Status: Granted</span>
                    <span className="tabular-nums text-xs">
                      Timestamp: {activeVerificationRequest.consent_timestamp ? new Date(activeVerificationRequest.consent_timestamp).toLocaleString() : new Date().toLocaleString()}
                    </span>
                  </div>

                  {/* LinkedIn OAuth Steps */}
                  <div className="border border-line rounded-lg bg-panel p-4 space-y-3">
                    <h3 className="text-xs font-bold text-ink uppercase tracking-wider">
                      LinkedIn Account Sign-In
                    </h3>

                    {linkedInNotice && (
                      <div
                        className={`p-3 rounded-lg text-xs border ${
                          linkedInNotice.type === "fallback"
                            ? "bg-well border-line text-soft"
                            : "bg-bad-tint border-bad-line text-bad"
                        }`}
                      >
                        <div className="font-semibold mb-0.5">
                          {linkedInNotice.type === "fallback"
                            ? "LinkedIn sign-in unavailable in this environment"
                            : "LinkedIn sign-in not completed"}
                        </div>
                        <p className="leading-relaxed">{linkedInNotice.message}</p>
                        <p className="mt-1 text-xs text-mute">
                          Continue using the manual document verification step below — the rest of
                          the verification pipeline is unaffected.
                        </p>
                      </div>
                    )}

                    {mockLinkedInStep !== 3 && (
                      <>
                        <button
                          onClick={() => handleConnectLinkedIn(activeVerificationRequest.id)}
                          disabled={startingLinkedIn}
                          className="px-4 py-2 bg-[#0077B5] hover:bg-[#006097] text-white font-semibold text-xs rounded-lg transition inline-flex items-center gap-1.5 disabled:opacity-60"
                        >
                          {startingLinkedIn ? (
                            <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <Zap className="w-3.5 h-3.5 fill-white text-white" />
                          )}
                          <span>
                            {startingLinkedIn ? "Redirecting to LinkedIn..." : "Sign in with LinkedIn"}
                          </span>
                        </button>
                        <p className="text-xs text-mute leading-relaxed">
                          You'll be redirected to LinkedIn to approve sharing your name, email and
                          profile picture. This confirms control of a LinkedIn account — it is not an
                          identity verification, and it is never used in scoring or ranking.
                        </p>
                      </>
                    )}

                    {mockLinkedInStep === 3 && activeVerificationRequest.linkedin && (
                      <div className="p-3 bg-good-tint border border-good-line rounded-lg text-xs space-y-2 text-good">
                        <div className="font-bold flex items-center gap-1.5">
                          <CheckCircle2 className="w-4 h-4 text-good" />
                          <span>\u2713 LinkedIn Sign-In Confirmed</span>
                        </div>
                        <div className="tabular-nums text-xs grid grid-cols-2 gap-2 text-soft">
                          <div><strong>Name:</strong> {activeVerificationRequest.linkedin.name}</div>
                          <div><strong>Email:</strong> {activeVerificationRequest.linkedin.email}</div>
                          <div><strong>Provider:</strong> LinkedIn / OpenID Connect</div>
                          <div>
                            <strong>Confirmed:</strong>{" "}
                            {activeVerificationRequest.linkedin.verified_at
                              ? new Date(activeVerificationRequest.linkedin.verified_at).toLocaleString()
                              : new Date().toLocaleString()}
                          </div>
                        </div>
                        <div className="inline-block px-2.5 py-0.5 rounded tabular-nums font-bold bg-solid text-on-solid text-xs">
                          ACCOUNT CONFIRMED
                        </div>
                        <p className="text-xs text-mute italic leading-normal border-t border-line-strong pt-1">
                          LinkedIn sign-in confirmed — never used in scoring or ranking. This confirms
                          control of a LinkedIn account, not identity. Professional claims still require
                          supporting evidence below.
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Supporting Documents Step */}
                  {mockLinkedInStep === 3 && (
                    <div className="border border-line rounded-lg bg-panel p-4 space-y-3">
                      <h3 className="text-xs font-bold text-ink uppercase tracking-wider">
                        Support Professional Claims
                      </h3>
                      <p className="text-xs text-mute">
                        Upload supporting documents (Experience Letter, employment certificate, etc.) to verify your resume claims.
                      </p>

                      {activeVerificationRequest.documents && activeVerificationRequest.documents.length > 0 ? (
                        <div className="space-y-2">
                          {activeVerificationRequest.documents.map((doc, dIdx) => (
                            <div key={dIdx} className="p-2.5 bg-well border border-line rounded-lg flex items-center justify-between text-xs">
                              <div className="flex items-center gap-2 text-ink">
                                <FileText className="w-4 h-4 text-accent" />
                                <span><strong>{doc.document_type}:</strong> {doc.filename}</span>
                              </div>
                              <span className="text-xs text-good font-semibold bg-good-tint px-2 py-0.5 rounded">Uploaded</span>
                            </div>
                          ))}
                        </div>
                      ) : null}

                      <div className="border border-dashed border-line hover:bg-hover rounded-xl p-4 text-center flex flex-col items-center justify-center gap-1.5 transition">
                        <FileText className="w-6 h-6 text-mute" />
                        <span className="text-xs font-medium text-ink">Supporting certificate (demo: adds a sample file)</span>
                        <div className="flex items-center gap-2 pt-1">
                          <button
                            disabled={uploadingDoc}
                            onClick={() => {
                              const filename = activeVerificationRequest.candidate_id === "C02" 
                                ? "marcus_vance_experience_letter.pdf" 
                                : "alex_rivera_certificate.pdf";
                              handleUploadSupportingDoc(
                                activeVerificationRequest.id,
                                activeVerificationRequest.candidate_id,
                                filename,
                                "Experience Letter"
                              );
                            }}
                            className="px-3 py-1 rounded bg-panel hover:bg-hover text-ink border border-line text-xs font-medium transition"
                          >
                            {uploadingDoc ? "Uploading..." : "Add a sample certificate"}
                          </button>
                        </div>
                      </div>

                      {/* Analyze button */}
                      {activeVerificationRequest.documents && activeVerificationRequest.documents.length > 0 && (
                        <div className="pt-2 border-t border-line flex justify-end">
                          <button
                            disabled={analyzingDoc}
                            onClick={() => handleAnalyzeEvidence(activeVerificationRequest.id, activeVerificationRequest.candidate_id)}
                            className="px-4 py-2 bg-solid hover:bg-solid-hover text-on-solid text-xs font-semibold rounded-lg transition inline-flex items-center gap-1"
                          >
                            <Activity className={`w-3.5 h-3.5 ${analyzingDoc ? 'animate-spin' : ''}`} />
                            <span>{analyzingDoc ? "Analyzing..." : "Analyze Evidence & Cross-Reference"}</span>
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="pt-2 flex items-center justify-end border-t border-line">
              <button
                type="button"
                onClick={closeVerificationScreen}
                className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-raised text-white hover:bg-hover transition"
              >
                Done / Return to HR Portal
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
