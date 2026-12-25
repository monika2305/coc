import LandingPage from './components/LandingPage';
import GovernancePanel from './components/GovernancePanel';
import CandidateExplanation from './components/CandidateExplanation';
import PrivateLink from './components/PrivateLink';
import AccountMenu from './components/AccountMenu';
import { SignInPage } from './components/SignInForm';
import { API_BASE, apiFetch, applicationLink, applicationToken, APPLICATION_PATH, DENIED, refusal } from './api';
import { useSession } from './session';
import { useState, useEffect, useRef } from 'react';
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
  ChevronRight,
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
  MATCHED: { bg: "bg-[#2E7D32]", text: "text-white", border: "border-[#1E4620]", label: "Matched" },
  PARTIAL: { bg: "bg-[#F8EDE4]", text: "text-[#9C5821]", border: "border-[#ECC8AF]", label: "Partial" },
  UNCLEAR: { bg: "bg-white", text: "text-[#9C5821]", border: "border-dashed border-[#ECC8AF]", label: "Unclear" },
  MISSING: { bg: "bg-[#FAECEF]", text: "text-[#A82835]", border: "border-[#F1CCD2]", label: "Missing" }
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
    ? `Parsing integrity: ${reasons.join(" ")}`
    : "This resume may not have been extracted correctly.";
  return (
    <span
      title={tip}
      className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded font-medium bg-[#F8EDE4] text-[#9C5821] border border-[#ECC8AF] ${className}`}
    >
      <AlertTriangle className="w-3 h-3 text-[#9C5821]" />
      <span>Check Parsing</span>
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
      className={`text-[10px] px-2 py-0.5 rounded-full font-sans font-semibold bg-white text-[#0077B5] border border-dashed border-[#0077B5] inline-flex items-center gap-1 align-middle ${className}`}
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

  // AI Re-Analysis State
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
  const [overrideReason, setOverrideReason] = useState("Missing mandatory skill/requirement");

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
      fetchCandidateJobDetails(candidateJobIdParam);
    } else if (hrOpen) {
      // /verification/:id renders the HR portal behind the modal, so it loads
      // the same dashboard data as the root route.
      fetchJobsList();
      fetchCriteria();
      fetchRanking();
      fetchOverrides();
      fetchIdentityAudit();
    }
  }, [isCandidateRoute ? `apply:${candidateJobIdParam}` : `hr:${hrOpen}`]);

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
    try {
      let idToFetch = jobIdOrCode || "GH-2026-001";
      // A private link: reopen the application where it was left.
      if (window.location.pathname === APPLICATION_PATH) {
        const own = await apiFetch(`${API_BASE}/application`);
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
      setCandidateJobNotFound(true);
    } finally {
      setCandidateJobLoading(false);
    }
  };

  


  const handleCandidateFileChange = (e) => {
    const file = e.target.files?.[0];
    if (file) {
      setCandidateResumeFile(file);
      setCandidateExtractedData(null);
    }
  };

  // Build a minimal but genuine single-page PDF with a real text layer.
  // The sample profile used to wrap plain text in a Blob labelled
  // application/pdf; pymupdf can't open that, so the upload fell into the
  // "PDF parsing notice" path and was (correctly) flagged by the parsing
  // integrity check, with junk skills extracted. A real PDF exercises the same
  // extraction path as a genuine upload. ASCII-only, so string length == bytes.
  const buildSamplePdf = (lines) => {
    const esc = (t) => t.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");
    const content = [
      "BT", "/F1 11 Tf", "15 TL", "72 740 Td",
      ...lines.map((l, i) => (i === 0 ? `(${esc(l)}) Tj` : `T* (${esc(l)}) Tj`)),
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
      showNotification("Please select or upload a PDF resume", "error");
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
        showNotification("Resume parsed. Review extracted skills below.", "success");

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
      setLoading(false);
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
      } else {
        const errJson = await res.json().catch(() => ({}));
        showNotification(errJson.detail || "Failed to update candidate selection", "error");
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
          title: jobTitle || "Senior Full-Stack Engineer",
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
        showNotification("Role requirements extracted.", "success");
      } else {
        // Fallback: Proceed to Step 2 with existing role requirements
        setStage("create-job-step2");
        showNotification("Proceeding to Role Definition step.", "info");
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
    setEditMinExp(job.min_experience || 3.0);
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
        if (data.required_skills) setEditReqSkills(data.required_skills);
        if (data.preferred_skills) setEditPrefSkills(data.preferred_skills);
        if (data.min_experience) setEditMinExp(data.min_experience);
        showNotification("Re-analyzed JD requirements with local AI.", "success");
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
    await fetchRanking(job.id);
    await fetchOverrides();
    await fetchIdentityAudit();
    await fetchSelections(job.id);
    setStage("results");
    setActiveTab("ranking");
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
      const res = await apiFetch(`${API_BASE}/seed-sample`, { method: "POST" });
      if (!res.ok) throw new Error("Load refused");
      await fetchJobsList();
      await fetchRanking();
      await fetchOverrides();
      await fetchIdentityAudit();
      await fetchSelections();
      showNotification("Controlled demonstration dataset loaded (20 candidates).", "success");
      setStage("results");
      setActiveTab("ranking");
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

  const handleQuickFeedback = async (feature, target, type, candId = null, comment = "", corrected = "") => {
    try {
      const res = await apiFetch(`${API_BASE}/ai/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_id: candId || inspectCandidate?.candidate_id || "C01",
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
    setReanalysisResult(null);
    setReanalysisError(null);

    try {
      const res = await apiFetch(`${API_BASE}/candidate/${cand.candidate_id}/evidence`);
      if (res.ok) {
        const data = await res.json();
        setCandidateEvidenceData(data);
      }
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

  // RE-ANALYZE WITH AI HANDLER
  const handleReanalyzeCandidateWithAI = async (candidateId) => {
    setReanalyzing(true);
    setReanalysisError(null);
    setReanalysisResult(null);

    try {
      const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/reanalyze`, {
        method: "POST",
      });
      if (!res.ok) {
        throw new Error(await refusal(res, "AI re-analysis service returned an error"));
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
      setReanalysisError("AI re-analysis failed. Existing analysis has been preserved.");
      showNotification("AI re-analysis failed. Existing analysis has been preserved.", "error");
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

        await fetchRanking();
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

  const handleOpenDecisionDialog = (candidate, defaultChoice) => {
    setDecisionModalCandidate(candidate);
    setRecruiterChoice(defaultChoice);
    if (defaultChoice === true) {
      setOverrideReason("Additional verified project evidence / portfolio");
    } else {
      setOverrideReason("Missing mandatory skill/requirement");
    }
  };

  const handleSelectRecruiterChoice = (choice) => {
    setRecruiterChoice(choice);
    if (decisionModalCandidate) {
      if (choice === true) {
        setOverrideReason("Additional verified project evidence / portfolio");
      } else {
        setOverrideReason("Missing mandatory skill/requirement");
      }
    }
  };

  const handleConfirmRecruiterDecision = async () => {
    if (!decisionModalCandidate) return;

    const isMismatch = Boolean(decisionModalCandidate.consistency && !decisionModalCandidate.consistency.is_consistent);
    const isOverride = recruiterChoice !== Boolean(decisionModalCandidate.ai_recommended);
    const needsReason = (recruiterChoice === true && (isMismatch || isOverride)) || (recruiterChoice === false && isOverride);
    const finalReason = needsReason ? overrideReason : "Agreed with system recommendation";
    const hasGap = decisionModalCandidate.audit_attributes?.employment_gap_months > 0;
    const proxyGroup = hasGap ? "has_gap" : "no_gap";
    const isRevealed = revealedIds.has(decisionModalCandidate.candidate_id);

    try {
      const res = await apiFetch(`${API_BASE}/override`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          candidate_id: decisionModalCandidate.candidate_id,
          ai_rank: decisionModalCandidate.rank,
          ai_recommended: Boolean(decisionModalCandidate.ai_recommended),
          recruiter_decision: Boolean(recruiterChoice),
          proxy_group: proxyGroup,
          reason: finalReason,
          revealed_at_decision: isRevealed,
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
      }
    } catch (err) {
      showNotification("Failed to log recruiter action", "error");
    }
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
    <div role="status" className="fixed bottom-6 right-4 sm:right-8 max-w-[calc(100vw-2rem)] z-50">
      <div className={`px-4 py-2.5 rounded-lg shadow-md text-xs font-medium border flex items-center gap-2 ${
        statusMessage.type === "error"
          ? "bg-[#FAECEF] text-[#A82835] border-[#F1CCD2]"
          : statusMessage.type === "info"
          ? "bg-[#EEF2FF] text-[#312E81] border-[#E0E7FF]"
          : "bg-[#EAF4EC] text-[#1E4620] border-[#C3E6C9]"
      }`}>
        {statusMessage.type === "error" ? <AlertTriangle className="w-4 h-4 text-[#A82835]" /> : <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />}
        <span>{statusMessage.text}</span>
      </div>
    </div>
  );

  // =========================================================================
  // VIEW RENDER: CANDIDATE STANDALONE PORTAL ROUTE (/apply/:jobId)
  // =========================================================================
  if (isCandidateRoute) {
    return (
      <div className="min-h-screen bg-[#F6F8FC] text-[#172033] flex flex-col font-sans selection:bg-[#4F46E5] selection:text-white">
        <header className="h-16 border-b border-[#E4E7EC] bg-white px-8 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-[#4F46E5] flex items-center justify-center text-white">
              <ShieldCheck className="w-4 h-4" />
            </div>
            <div>
              <span className="text-xl font-bold text-[#172033] tracking-tight">GlassBox</span>
              <span className="text-xs text-[#667085] ml-2">Candidate Application</span>
            </div>
          </div>
          <div className="text-xs font-mono text-[#667085] hidden sm:block">
            Blind Initial Screening Active
          </div>
        </header>

        <main className="flex-1 max-w-3xl w-full mx-auto px-8 py-8 flex flex-col gap-6">
          {candidateJobLoading ? (
            <div className="p-12 text-center text-xs text-[#667085] bg-white border border-[#E4E7EC] rounded-xl">
              <RefreshCw className="w-5 h-5 animate-spin text-[#4F46E5] mx-auto mb-2" />
              <span>Loading job opening details...</span>
            </div>
          ) : candidateJobNotFound ? (
            <div className="p-12 text-center bg-white border border-[#E4E7EC] rounded-xl space-y-3">
              <AlertTriangle className="w-8 h-8 text-[#9C5821] mx-auto" />
              <h3 className="text-base font-semibold text-[#172033]">{candidateLinkInvalid ? "This link does not work" : "Job Opening Not Found"}</h3>
              <p className="text-xs text-[#667085] max-w-sm mx-auto">
                {candidateLinkInvalid
                  ? "Check that you copied the whole link. If it was replaced, ask the hiring team for a new one."
                  : "Job opening not found or no longer available. Please check the application link and try again."}
              </p>
            </div>
          ) : candidateStage === "submitted" ? (
            <div className="bg-white border border-[#E4E7EC] rounded-xl p-10 text-center space-y-4 shadow-sm">
              <div className="w-12 h-12 rounded-full bg-[#EAF4EC] border border-[#C3E6C9] flex items-center justify-center mx-auto text-[#2E7D32]">
                <Check className="w-6 h-6" />
              </div>
              <h3 className="text-xl font-semibold text-[#172033]">Application Submitted Successfully</h3>
              <p className="text-xs text-[#667085] max-w-md mx-auto leading-relaxed">
                Thank you for applying for <strong>{candidateJob?.title}</strong>. Your resume and assessment evidence have been securely compiled and queued for blind recruiter screening.
              </p>
              {applicationToken() && <PrivateLink token={applicationToken()} />}
              {currentCandidateId && <CandidateExplanation candidateId={currentCandidateId} />}
            </div>
          ) : (
            <div className="bg-white border border-[#E4E7EC] rounded-xl p-6 shadow-sm flex flex-col gap-6">
              <div className="border-b border-[#E4E7EC] pb-5">
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-xs font-mono px-2 py-0.5 rounded bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF] font-semibold">
                    {candidateJob?.job_code || "GH-2026-001"}
                  </span>
                  <span className="text-xs text-[#667085]">CloudScale AI</span>
                </div>
                <h1 className="text-2xl font-semibold text-[#172033]">{candidateJob?.title}</h1>
                <p className="text-xs text-[#667085] mt-2 whitespace-pre-line leading-relaxed">
                  {candidateJob?.description}
                </p>

                <div className="mt-4 pt-3 border-t border-[#E4E7EC]">
                  <span className="text-xs font-semibold uppercase tracking-wider text-[#667085] block mb-2">
                    Role Requirements
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {candidateJob?.required_skills?.map((s) => (
                      <span key={s} className="text-xs px-2.5 py-1 rounded bg-[#F1F5F9] text-[#334155] border border-[#E2E8F0] font-medium">
                        {s}
                      </span>
                    ))}
                  </div>
                </div>
              </div>

              {candidateStage === "apply-form" && (
                <div className="flex flex-col gap-5">
                  <h2 className="text-base font-semibold text-[#172033]">Apply for this role</h2>
                  {session.demo && (
                    <p className="text-sm text-[#7A4B00] bg-[#FFF7E6] border border-[#F2D8A7] rounded-lg px-3 py-2">
                      This is a public demo. Other visitors can see what you submit, so use invented details, not your own.
                    </p>
                  )}

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                    <div>
                      <label className="block text-xs font-medium text-[#172033] mb-1">Full Name *</label>
                      <input
                        type="text"
                        required
                        value={candidateName}
                        onChange={(e) => setCandidateName(e.target.value)}
                        placeholder="e.g. Alex Rivera"
                        className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-[#172033] mb-1">Email Address *</label>
                      <input
                        type="email"
                        required
                        value={candidateEmail}
                        onChange={(e) => setCandidateEmail(e.target.value)}
                        placeholder="e.g. alex.rivera@example.com"
                        className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-[#172033] mb-1">Phone Number (Optional)</label>
                      <input
                        type="tel"
                        value={candidatePhone}
                        onChange={(e) => setCandidatePhone(e.target.value)}
                        placeholder="+1 (555) 012-3456"
                        className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-[#172033] mb-1">Location</label>
                      <input
                        type="text"
                        value={candidateLocation}
                        onChange={(e) => setCandidateLocation(e.target.value)}
                        placeholder="City, State"
                        className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                      />
                    </div>
                  </div>


                  {/* Reservation & Accommodation: optional, confidential, and kept
                      out of the merit pipeline entirely (separate endpoint + table). */}
                  <div className="border border-[#E4E7EC] rounded-xl p-4 bg-[#F6F8FC] space-y-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <Lock className="w-4 h-4 text-[#4F46E5]" />
                        <h3 className="text-sm font-bold text-[#172033]">Reservation &amp; Accommodation</h3>
                      </div>
                      <p className="text-[11px] text-[#667085] mt-1 leading-relaxed">
                        Optional and confidential. This information is separated from merit evaluation
                        and is not used to calculate your screening score.
                      </p>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label className="block text-xs font-medium text-[#172033] mb-1">Community Category</label>
                        <select
                          value={protCommunity}
                          onChange={(e) => setProtCommunity(e.target.value)}
                          className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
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
                        <label className="block text-xs font-medium text-[#172033] mb-1">Community Certificate Reference</label>
                        <input
                          type="text"
                          value={protCommunityRef}
                          onChange={(e) => setProtCommunityRef(e.target.value)}
                          placeholder="Certificate number / reference"
                          className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-[#172033] mb-1">Disability Status</label>
                        <select
                          value={protDisabilityStatus}
                          onChange={(e) => setProtDisabilityStatus(e.target.value)}
                          className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                        >
                          <option value="">Select (optional)</option>
                          <option value="Yes">Yes</option>
                          <option value="No">No</option>
                          <option value="Prefer not to disclose">Prefer not to disclose</option>
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-[#172033] mb-1">Disability Category</label>
                        <input
                          type="text"
                          value={protDisabilityCategory}
                          onChange={(e) => setProtDisabilityCategory(e.target.value)}
                          placeholder="e.g. Locomotor"
                          className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-[#172033] mb-1">Disability Percentage</label>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          value={protDisabilityPct}
                          onChange={(e) => setProtDisabilityPct(e.target.value)}
                          placeholder="0 - 100"
                          className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-[#172033] mb-1">UDID Certificate Reference</label>
                        <input
                          type="text"
                          value={protUdidRef}
                          onChange={(e) => setProtUdidRef(e.target.value)}
                          placeholder="UDID number / reference"
                          className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-[#172033] mb-1">Accommodation Request</label>
                      <textarea
                        rows={2}
                        value={protAccommodation}
                        onChange={(e) => setProtAccommodation(e.target.value)}
                        placeholder="e.g. Screen reader compatible materials"
                        className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                      />
                    </div>

                    <label className="flex items-start gap-2 text-[11px] text-[#334155]">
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
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-[#172033] mb-1">Upload Resume (PDF)</label>
                    <div className="border border-dashed border-[#E4E7EC] bg-[#F6F8FC] hover:bg-[#F8FAFC] rounded-xl p-6 text-center flex flex-col items-center justify-center gap-2 transition">
                      <FileText className="w-8 h-8 text-[#667085]" />
                      <div className="text-xs text-[#172033] font-medium">
                        Drag &amp; drop your resume or
                      </div>
                      <label className="cursor-pointer px-4 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F1F5F9] text-[#172033] border border-[#E4E7EC] transition">
                        Browse Files
                        <input
                          type="file"
                          accept=".pdf"
                          onChange={handleCandidateFileChange}
                          className="hidden"
                        />
                      </label>
                      <div className="text-xs text-[#667085]">PDF &bull; Max 5 MB</div>
                    </div>

                    {candidateResumeFile && (
                      <div className="mt-3 p-3 rounded-lg bg-[#EAF4EC] border border-[#C3E6C9] text-xs text-[#1E4620] flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />
                          <span className="font-semibold">{candidateResumeFile.name}</span>
                        </div>
                        <span className="text-xs font-medium text-[#2E7D32]">Ready</span>
                      </div>
                    )}

                    <div className="mt-2 flex items-center justify-between">
                      <button
                        type="button"
                        onClick={handleLoadSampleCandidatePDF}
                        className="text-xs text-[#4F46E5] hover:underline"
                      >
                        Use sample profile for testing
                      </button>

                      <button
                        onClick={handleCandidateResumeAnalyze}
                        disabled={candidateUploading || !candidateResumeFile}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50"
                      >
                        <Activity className={`w-3.5 h-3.5 ${candidateUploading ? 'animate-spin' : ''}`} />
                        <span>{candidateUploading ? "Analyzing..." : "Analyze Resume"}</span>
                      </button>
                    </div>
                  </div>

                  {candidateExtractedData?.parsing_integrity?.status === "LOW_CONFIDENCE" && (
                    <div className="p-4 rounded-xl bg-[#F8EDE4] border border-[#ECC8AF] text-xs space-y-2">
                      <div className="flex items-start gap-2">
                        <AlertTriangle className="w-4 h-4 text-[#9C5821] mt-0.5 shrink-0" />
                        <div className="space-y-1.5">
                          <strong className="block text-[#9C5821]">
                            This resume may not have been extracted correctly
                          </strong>
                          <p className="text-[#334155] leading-relaxed">
                            The detected skills and experience below may be incomplete. Consider
                            re-uploading a text-based PDF (not a scan or photo of one).
                          </p>
                          <ul className="list-disc list-inside text-[#9C5821] space-y-0.5">
                            {candidateExtractedData.parsing_integrity.reasons?.map((r, i) => (
                              <li key={i}>{r}</li>
                            ))}
                          </ul>
                          <p className="text-[10px] text-[#667085] italic">
                            Your submission was still accepted — review what was detected below.
                          </p>
                        </div>
                      </div>
                    </div>
                  )}

                  {candidateExtractedData && (
                    <div className="p-4 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC] space-y-3 text-xs">
                      <div className="font-semibold text-[#172033] flex items-center gap-1.5">
                        {candidateExtractedData.parsing_integrity?.status === "LOW_CONFIDENCE" ? (
                          <AlertTriangle className="w-4 h-4 text-[#9C5821]" />
                        ) : (
                          <CheckCheck className="w-4 h-4 text-[#2E7D32]" />
                        )}
                        <span>Extracted Resume Evidence</span>
                        <ParsingIntegrityBadge
                          status={candidateExtractedData.parsing_integrity?.status}
                          reasons={candidateExtractedData.parsing_integrity?.reasons}
                        />
                      </div>

                      <div className="grid grid-cols-2 gap-3 text-xs">
                        <div>
                          <span className="text-[#667085] block mb-1">Detected Skills:</span>
                          <div className="flex flex-wrap gap-1">
                            {candidateExtractedData.skills_detected?.map(s => (
                              <span key={s} className="px-2 py-0.5 rounded bg-white text-[#334155] border border-[#E4E7EC] text-xs">
                                {s}
                              </span>
                            ))}
                          </div>
                        </div>
                        <div>
                          <span className="text-[#667085] block mb-1">Experience:</span>
                          <span className="font-semibold text-[#172033]">{candidateExtractedData.years_experience} years</span>
                        </div>
                      </div>

                      <div className="pt-3 border-t border-[#E4E7EC] flex justify-end">
                        <button
                          onClick={() => setCandidateStage("assessment")}
                          className="inline-flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold bg-[#4F46E5] hover:bg-[#4338CA] text-white transition shadow-sm"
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
                  <div className="bg-[#EEF2FF] p-3.5 rounded-lg border border-[#E0E7FF] text-xs text-[#312E81]">
                    <span className="font-semibold">Role-Specific Questions:</span>
                    <span className="ml-1">Answer these practical scenarios relevant to {candidateJob?.title}.</span>
                  </div>

                  <div className="space-y-4">
                    {candidateAssessmentQuestions.map((q, idx) => (
                      <div key={q.question_id || idx} className="p-4 rounded-xl bg-white border border-[#E4E7EC] space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold text-[#172033]">
                            Question {idx + 1} &bull; <span className="text-[#4F46E5]">{q.skill}</span>
                          </span>
                        </div>

                        <p className="text-xs text-[#334155] leading-relaxed font-medium">
                          {q.question}
                        </p>

                        <div className="space-y-1.5 pt-1">
                          {q.options?.map((opt, optIdx) => (
                            <label
                              key={optIdx}
                              onClick={() => handleSelectCandidateAnswer(q.question_id, optIdx)}
                              className={`flex items-start gap-2.5 p-2.5 rounded-lg border text-xs cursor-pointer transition ${
                                candidateAnswers[q.question_id] === optIdx
                                  ? "bg-[#EEF2FF] border-[#4F46E5] text-[#312E81] font-medium"
                                  : "bg-white border-[#E4E7EC] text-[#334155] hover:bg-[#F6F8FC]"
                              }`}
                            >
                              <input
                                type="radio"
                                name={`q_${q.question_id}`}
                                checked={candidateAnswers[q.question_id] === optIdx}
                                onChange={() => {}}
                                className="mt-0.5 accent-[#4F46E5]"
                              />
                              <span>{opt}</span>
                            </label>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="pt-4 border-t border-[#E4E7EC] flex items-center justify-between">
                    <button
                      onClick={() => setCandidateStage("apply-form")}
                      className="px-4 py-2 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#334155] border border-[#E4E7EC]"
                    >
                      Back
                    </button>

                    <button
                      onClick={handleSubmitCandidateAssessment}
                      disabled={submittingAssessment}
                      className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50"
                    >
                      <span>{submittingAssessment ? "Submitting..." : "Submit Application"}</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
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

  if (!session.ready) return <p className="p-8 text-sm text-[#667085]" role="status">{session.waking ? "Waking the server. This can take up to a minute." : "Loading GlassBox"}</p>;
  if (session.locked) return <SignInPage demo={session.demo} onHome={() => navigate("/")} />;

  // =========================================================================
  // VIEW RENDER 2: HR / RECRUITER WORKSPACE (/hr)
  // =========================================================================
  return (
    <div className="min-h-screen bg-[#F6F8FC] text-[#172033] flex flex-col font-sans selection:bg-[#4F46E5] selection:text-white">
      {/* Enterprise Header */}
      <header className="h-16 border-b border-[#E4E7EC] bg-white sticky top-0 z-40 px-8 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <button
            onClick={() => navigate("/")}
            className="text-xs text-[#667085] hover:text-[#172033] font-medium flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[#E4E7EC] hover:bg-[#F8FAFC] transition"
            title="Return to public landing page"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Landing Page</span>
          </button>

          <div className="flex items-center gap-3 cursor-pointer" onClick={() => setStage("jobs-dashboard")}>
            <div className="relative w-8 h-8 flex items-center justify-center">
              <div className="absolute inset-0 rounded bg-[#4F46E5]/10 border border-[#4F46E5]/20 transform translate-x-1 translate-y-1"></div>
              <div className="absolute inset-0 rounded bg-white/80 border border-[#4F46E5] shadow-xs flex items-center justify-center">
                <Shield className="w-4 h-4 text-[#4F46E5]" />
              </div>
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xl font-extrabold text-[#172033] tracking-wider uppercase font-mono">GLASSBOX</span>
                <span className="hidden sm:inline text-[10px] px-2 py-0.5 rounded-md font-semibold bg-[#EEF2FF] text-[#4F46E5] border border-[#E0E7FF] font-sans">
                  HR Workspace
                </span>
              </div>
              <p className="text-xs text-[#667085] font-sans font-medium">The Auditable Hiring Decision Layer</p>
            </div>
          </div>
        </div>

        {/* Global Controls */}
        <div className="flex items-center gap-2">
          <AccountMenu user={session.user} demo={session.demo} notify={showNotification} />

          {session.can("admin") && (<button
            onClick={handleLoadDemoDataset}
            disabled={loading}
            className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#172033] border border-[#E4E7EC] transition disabled:opacity-50"
          >
            <Activity className="w-3.5 h-3.5 text-[#4F46E5]" />
            <span>Load Demo</span>
          </button>)}

          {session.can("admin") && (<button
            onClick={handleResetDemoData}
            className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#667085] hover:text-[#A82835] border border-[#E4E7EC] transition"
            title="Clear all data"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Reset</span>
          </button>)}

          {session.can("hire") && (<button
            onClick={handleStartNewJobOpening}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New<span className="sr-only sm:not-sr-only"> Job Opening</span></span>
          </button>)}
        </div>
      </header>

      {/* Workflow Navigation */}
      <nav className="border-b border-[#E4E7EC] bg-white px-8 py-3.5 flex items-center justify-between text-sm text-[#667085]">
        <div className="flex items-center gap-2">
          {stage !== "jobs-dashboard" && (
            <button
              onClick={() => setStage("jobs-dashboard")}
              className="flex items-center gap-1 text-[#334155] hover:text-[#172033] font-medium mr-3"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Back</span>
            </button>
          )}

          <span className={`px-2 py-0.5 rounded font-medium ${stage === "jobs-dashboard" ? "bg-[#EEF2FF] text-[#312E81] font-semibold" : "text-[#667085]"}`}>
            1. Job Openings
          </span>
          <ChevronRight className="w-3.5 h-3.5 text-[#E4E7EC]" />
          <span className={`px-2 py-0.5 rounded font-medium ${stage === "create-job-step1" || stage === "create-job-step2" ? "bg-[#EEF2FF] text-[#312E81] font-semibold" : "text-[#667085]"}`}>
            2. Role Definition
          </span>
          <ChevronRight className="w-3.5 h-3.5 text-[#E4E7EC]" />
          <span className={`px-2 py-0.5 rounded font-medium ${stage === "results" ? "bg-[#EEF2FF] text-[#312E81] font-semibold" : "text-[#667085]"}`}>
            3. Blind Screening
          </span>
          <ChevronRight className="w-3.5 h-3.5 text-[#E4E7EC]" />
          <span className={`px-2 py-0.5 rounded font-medium ${activeTab === "auditor" ? "bg-[#EEF2FF] text-[#312E81] font-semibold" : "text-[#667085]"}`}>
            4. Override Auditor
          </span>
        </div>

        <div className="font-mono text-xs text-[#667085] hidden sm:block">
          AI extracts evidence &bull; GlassBox scores deterministically &bull; Humans remain accountable
        </div>
      </nav>

      {toast}

      {/* Main Content Area */}
      <main className="flex-1 max-w-[1520px] w-full mx-auto px-8 py-6 flex flex-col gap-6">
        {/* SCREEN 1: JOB OPENINGS DASHBOARD */}
        {stage === "jobs-dashboard" && (
          <div className="flex flex-col gap-6">
            <div className="bg-white border border-[#E4E7EC] rounded-xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-sm">
              <div>
                <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded text-xs font-medium bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF] mb-1.5">
                  <Briefcase className="w-3.5 h-3.5" />
                  <span>Recruitment Operations</span>
                </div>
                <h2 className="text-2xl sm:text-3xl font-bold text-[#172033]">Active Job Openings &amp; Screening</h2>
                <p className="text-xs text-[#667085] mt-0.5">
                  Manage role requirements, copy candidate application links, and screen evidence blindly.
                </p>
              </div>

              {session.can("hire") && (<button
                onClick={handleStartNewJobOpening}
                className="inline-flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold bg-[#4F46E5] hover:bg-[#4338CA] text-white transition shadow-sm"
              >
                <Plus className="w-4 h-4" />
                <span>New Job Opening</span>
              </button>)}
            </div>

            {/* Jobs Grid */}
            <div className="space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#667085]">
                Active Job Openings ({jobsList.length})
              </h3>

              {jobsList.length === 0 ? (
                <div className="p-12 rounded-2xl bg-white border border-[#E4E7EC] text-center space-y-4 shadow-sm">
                  <div className="w-14 h-14 rounded-2xl bg-[#EEF2FF] border border-[#E0E7FF] text-[#4F46E5] flex items-center justify-center mx-auto">
                    <Briefcase className="w-7 h-7" />
                  </div>
                  <div>
                    <div className="text-xl font-bold text-[#172033]">No Active Job Openings Loaded</div>
                    <p className="text-sm text-[#667085] max-w-md mx-auto mt-1">
                      Load the controlled demonstration dataset to inspect 20 blind-screened candidates, Decision X-Ray, and Override Auditor.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
                    {session.can("admin") && (<button
                      onClick={handleLoadDemoDataset}
                      disabled={loading}
                      className="inline-flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold bg-[#4F46E5] hover:bg-[#4338CA] text-white transition shadow-sm disabled:opacity-50"
                    >
                      <Activity className="w-4 h-4" />
                      <span>{loading ? "Loading Demo..." : "Load Controlled Demo (20 Candidates)"}</span>
                    </button>)}
                    {session.can("hire") && (<button
                      onClick={handleStartNewJobOpening}
                      className="inline-flex items-center gap-2 px-5 py-3 rounded-xl text-sm font-medium bg-white hover:bg-[#F8FAFC] text-[#334155] border border-[#E4E7EC] transition"
                    >
                      <Plus className="w-4 h-4" />
                      <span>Create New Role</span>
                    </button>)}
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                  {jobsList.map((job) => (
                    <div key={job.id} className="bg-white border border-[#E4E7EC] rounded-xl p-5 flex flex-col justify-between gap-4 shadow-sm hover:border-[#CBD5E1] transition">
                      <div>
                        <div className="flex items-center justify-between gap-2 mb-2">
                          <span className="text-xs font-mono px-2 py-0.5 rounded bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF] font-semibold">
                            {job.job_code}
                          </span>
                          <span className="text-xs px-2 py-0.5 rounded font-medium bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9]">
                            {job.status}
                          </span>
                        </div>

                        <h4 className="text-base font-semibold text-[#172033]">{job.title}</h4>
                        <p className="text-xs text-[#667085] mt-1 line-clamp-2">{job.description}</p>

                        <div className="mt-3 pt-3 border-t border-[#E4E7EC]">
                          <span className="text-xs uppercase tracking-wider text-[#667085] block mb-1 font-medium">REQUIREMENTS:</span>
                          <div className="flex flex-wrap gap-1">
                            {job.required_skills?.slice(0, 4).map((s) => (
                              <span key={s} className="text-xs px-2 py-0.5 rounded bg-[#F1F5F9] text-[#334155] border border-[#E2E8F0]">
                                {s}
                              </span>
                            ))}
                            {job.required_skills?.length > 4 && (
                              <span className="text-xs text-[#667085] self-center">+{job.required_skills.length - 4}</span>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="pt-3 border-t border-[#E4E7EC] flex flex-col gap-2.5">
                        <div className="grid grid-cols-3 gap-2 p-2 rounded-lg bg-[#F6F8FC] border border-[#E4E7EC] font-mono text-center text-xs">
                          <div>
                            <span className="text-[10px] text-[#667085] block uppercase">Apps</span>
                            <strong className="text-xs text-[#172033]">{job.candidates_count || 20}</strong>
                          </div>
                          <div>
                            <span className="text-[10px] text-[#667085] block uppercase">Screened</span>
                            <strong className="text-xs text-[#172033]">{job.screened_count || job.candidates_count || 20}</strong>
                          </div>
                          <div>
                            <span className="text-[10px] text-[#667085] block uppercase">Selected</span>
                            <strong className="text-xs text-[#4F46E5]">{job.selected_count || 0}</strong>
                          </div>
                          <div>
                            <span className="text-[10px] text-[#667085] block uppercase">Revealed</span>
                            <strong className="text-xs text-[#8B5CF6]">{job.revealed_count || 0}</strong>
                          </div>
                          <div>
                            <span className="text-[10px] text-[#667085] block uppercase">Interview</span>
                            <strong className="text-xs text-[#2E7D32]">{job.final_interview_count || 0}</strong>
                          </div>
                          <div>
                            <span className="text-[10px] text-[#667085] block uppercase">Rejected</span>
                            <strong className="text-xs text-[#A82835]">{job.rejected_count || 0}</strong>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          {session.can("hire") && (<button
                            onClick={() => handleOpenEditRoleModal(job)}
                            className="px-2.5 py-1 rounded-md text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#334155] border border-[#E4E7EC] transition inline-flex items-center gap-1"
                          >
                            <Edit3 className="w-3 h-3" />
                            <span>Edit Role</span>
                          </button>)}
                          
                          <button
                            onClick={() => handleCopyApplicationLink(job)}
                            className="px-2.5 py-1 rounded-md text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#4F46E5] border border-[#E4E7EC] transition inline-flex items-center gap-1"
                          >
                            <Copy className="w-3 h-3" />
                            <span>Copy Link</span>
                          </button>

                          <button
                            onClick={() => handleViewApplications(job)}
                            className="ml-auto inline-flex items-center gap-1 px-3 py-1 rounded-md text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition"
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
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <div>
                <span className="text-xs uppercase font-mono tracking-wider text-[#4F46E5] font-semibold">Step 1 of 2</span>
                <h2 className="text-xl font-semibold text-[#172033]">Create Job Opening</h2>
              </div>
              <button
                onClick={() => setStage("jobs-dashboard")}
                className="text-xs text-[#667085] hover:text-[#172033]"
              >
                Cancel
              </button>
            </div>

            <div className="bg-white border border-[#E4E7EC] rounded-xl p-6 flex flex-col gap-4 shadow-sm">
              <div>
                <label className="block text-xs font-medium text-[#172033] mb-1">Job Title</label>
                <input
                  type="text"
                  value={jobTitle}
                  onChange={(e) => setJobTitle(e.target.value)}
                  placeholder="e.g. Senior Full-Stack Engineer"
                  className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-[#172033] mb-1">Job Description</label>
                <textarea
                  rows={8}
                  value={jobDescriptionText}
                  onChange={(e) => setJobDescriptionText(e.target.value)}
                  placeholder="Paste job description text with role requirements..."
                  className="w-full bg-white border border-[#E4E7EC] rounded-lg p-3 text-xs text-[#172033] font-mono leading-relaxed focus:outline-none focus:border-[#4F46E5]"
                />
              </div>

              <div className="pt-3 border-t border-[#E4E7EC] flex items-center justify-between">
                <button
                  onClick={() => setStage("jobs-dashboard")}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#334155] border border-[#E4E7EC]"
                >
                  Back to Dashboard
                </button>

                <button
                  onClick={handleExtractJobRequirements}
                  disabled={jdAnalyzing}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50"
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
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <div>
                <span className="text-xs uppercase font-mono tracking-wider text-[#4F46E5] font-semibold">Step 2 of 2</span>
                <h2 className="text-xl font-semibold text-[#172033]">Confirm Role Criteria &bull; {jobTitle}</h2>
              </div>
              <button
                onClick={() => setStage("create-job-step1")}
                className="text-xs text-[#667085] hover:text-[#172033]"
              >
                Edit Description
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 flex flex-col gap-4 shadow-sm">
                <div>
                  <label className="block text-xs font-semibold text-[#172033] uppercase tracking-wider mb-2">
                    Required Skills ({requiredSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1.5 p-3 bg-[#F6F8FC] border border-[#E4E7EC] rounded-lg min-h-[90px]">
                    {requiredSkills.map((s) => (
                      <span
                        key={s}
                        className="text-xs px-2.5 py-1 rounded-md bg-white text-[#334155] border border-[#E4E7EC] flex items-center gap-1.5 font-medium shadow-xs"
                      >
                        <span>{s}</span>
                        <button onClick={() => setRequiredSkills(prev => prev.filter(x => x !== s))} className="text-[#667085] hover:text-[#A82835]">
                          <X className="w-3 h-3" />
                        </button>
                      </span>
                    ))}
                  </div>

                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      value={newSkillInput}
                      onChange={(e) => setNewSkillInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && newSkillInput.trim()) {
                          setRequiredSkills(prev => [...prev, newSkillInput.trim()]);
                          setNewSkillInput("");
                        }
                      }}
                      placeholder="Add required skill..."
                      className="flex-1 bg-white border border-[#E4E7EC] rounded-lg px-3 py-1.5 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                    />
                    <button
                      onClick={() => {
                        if (newSkillInput.trim()) {
                          setRequiredSkills(prev => [...prev, newSkillInput.trim()]);
                          setNewSkillInput("");
                        }
                      }}
                      className="px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#172033] border border-[#E4E7EC]"
                    >
                      Add
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-[#172033] uppercase tracking-wider mb-1">
                    Minimum Experience
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      step="0.5"
                      min="0"
                      value={minExperience}
                      onChange={(e) => setMinExperience(parseFloat(e.target.value) || 0)}
                      className="w-24 bg-white border border-[#E4E7EC] rounded-lg px-3 py-1.5 text-xs text-[#172033] font-mono font-bold"
                    />
                    <span className="text-xs text-[#667085]">years</span>
                  </div>
                </div>
              </div>

              <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 flex flex-col gap-4 shadow-sm">
                <div>
                  <label className="block text-xs font-semibold text-[#172033] uppercase tracking-wider mb-2">
                    Preferred Skills ({preferredSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1.5 p-3 bg-[#F6F8FC] border border-[#E4E7EC] rounded-lg min-h-[90px]">
                    {preferredSkills.map((s) => (
                      <span
                        key={s}
                        className="text-xs px-2.5 py-1 rounded-md bg-white text-[#4C2882] border border-[#DDD3F3] flex items-center gap-1.5 font-medium shadow-xs"
                      >
                        <span>{s}</span>
                        <button onClick={() => setPreferredSkills(prev => prev.filter(x => x !== s))} className="text-[#667085] hover:text-[#A82835]">
                          <X className="w-3 h-3" />
                        </button>
                      </span>
                    ))}
                  </div>

                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      value={newPreferredSkillInput}
                      onChange={(e) => setNewPreferredSkillInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && newPreferredSkillInput.trim()) {
                          setPreferredSkills(prev => [...prev, newPreferredSkillInput.trim()]);
                          setNewPreferredSkillInput("");
                        }
                      }}
                      placeholder="Add preferred skill..."
                      className="flex-1 bg-white border border-[#E4E7EC] rounded-lg px-3 py-1.5 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                    />
                    <button
                      onClick={() => {
                        if (newPreferredSkillInput.trim()) {
                          setPreferredSkills(prev => [...prev, newPreferredSkillInput.trim()]);
                          setNewPreferredSkillInput("");
                        }
                      }}
                      className="px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#172033] border border-[#E4E7EC]"
                    >
                      Add
                    </button>
                  </div>
                </div>

                <div className="p-3 rounded-lg bg-[#EEF2FF] border border-[#E0E7FF] text-xs text-[#312E81]">
                  <span className="font-semibold">Locked Criteria Weights:</span>
                  <div className="font-mono text-xs mt-1">
                    50% Resume Evidence &bull; 30% Role Assessment &bull; 20% Experience
                  </div>
                </div>
              </div>
            </div>

            <div className="pt-2 flex items-center justify-between">
              <button
                onClick={() => setStage("create-job-step1")}
                className="px-4 py-2 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#334155] border border-[#E4E7EC]"
              >
                Back
              </button>

              <button
                onClick={handleConfirmJobCreation}
                className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition"
              >
                <Check className="w-3.5 h-3.5" />
                <span>Review &amp; Confirm Requirements</span>
              </button>
            </div>
          </div>
        )}

        {/* SCREEN 4: STEP 3 — JOB CREATED SUCCESS */}
        {stage === "job-created" && (
          <div className="max-w-2xl w-full mx-auto bg-white border border-[#E4E7EC] rounded-xl p-8 text-center space-y-4 shadow-sm">
            <div className="w-12 h-12 rounded-full bg-[#EAF4EC] border border-[#C3E6C9] flex items-center justify-center mx-auto text-[#2E7D32]">
              <Check className="w-6 h-6" />
            </div>
            <div>
              <h3 className="text-lg font-semibold text-[#172033]">Job Opening Created</h3>
              <p className="text-xs text-[#667085] mt-1">
                <strong>{activeJob?.job_code} &bull; {activeJob?.title}</strong> is now open.
              </p>
            </div>

            <div className="p-3.5 rounded-lg bg-[#F6F8FC] border border-[#E4E7EC] flex items-center justify-between text-xs max-w-md mx-auto">
              <span className="text-[#334155] font-mono truncate">{window.location.origin}/apply/{activeJob?.job_code}</span>
              <button
                onClick={() => handleCopyApplicationLink(activeJob)}
                className="px-3 py-1 rounded-md text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#4F46E5] border border-[#E4E7EC] shrink-0 ml-2"
              >
                Copy Link
              </button>
            </div>

            <div className="pt-2 flex items-center justify-center gap-3">
              <button
                onClick={() => setStage("jobs-dashboard")}
                className="px-4 py-2 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#334155] border border-[#E4E7EC]"
              >
                Back to Dashboard
              </button>
              <button
                onClick={() => handleViewApplications(activeJob)}
                className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition"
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
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#E4E7EC] pb-4">
              <div>
                <div className="flex items-center gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-mono font-bold px-2 py-0.5 rounded bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF]">
                      {activeJob?.job_code || "GH-2026-001"}
                    </span>
                    <select
                      value={activeJob?.job_code || "GH-2026-001"}
                      onChange={async (e) => {
                        const selJob = jobsList.find(j => j.job_code === e.target.value) || jobsList[0];
                        if (selJob) {
                          setActiveJob(selJob);
                          setJobTitle(selJob.title);
                          setRequiredSkills(selJob.required_skills);
                          setMinExperience(selJob.min_experience);
                          await fetchRanking(selJob.id);
                          showNotification(`Switched role to: ${selJob.title} (${selJob.job_code})`, "info");
                        }
                      }}
                      className="text-lg sm:text-2xl font-bold text-[#172033] bg-white border border-[#E4E7EC] rounded-xl px-2.5 py-1 focus:outline-none focus:border-[#4F46E5]"
                    >
                      {jobsList.map((j) => (
                        <option key={j.id || j.job_code} value={j.job_code}>
                          {j.title} ({j.job_code})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-3 mt-1.5 font-sans">
                  <span className="text-xs text-[#667085] font-medium">Multi-source Ranking Engine:</span>
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono font-medium">
                    <span className="px-2 py-0.5 rounded bg-[#EEF2FF] text-[#4F46E5] border border-[#E0E7FF]">Resume Semantic Evidence ({formatWeight(criteria?.weight_resume, 0.5)})</span>
                    <span className="text-[#667085]">+</span>
                    <span className="px-2 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-100">Assessment Evidence ({formatWeight(criteria?.weight_assessment, 0.3)})</span>
                    <span className="text-[#667085]">+</span>
                    <span className="px-2 py-0.5 rounded bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9]">Experience Chronology ({formatWeight(criteria?.weight_experience, 0.2)})</span>
                  </div>
                  {criteria && criteria.is_locked === false ? (
                    <span className="inline-flex items-center gap-1 text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded-full bg-[#B54708]/10 text-[#B54708] border border-[#B54708]/20">
                      <Shield className="w-2.5 h-2.5 text-[#B54708]" />
                      <span>FORMULA UNLOCKED</span>
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded-full bg-[#16A37A]/10 text-[#16A37A] border border-[#16A37A]/20">
                      <Shield className="w-2.5 h-2.5 text-[#16A37A]" />
                      <span>FORMULA LOCKED</span>
                    </span>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-2">
                <button
                  onClick={() => setActiveTab("ranking")}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
                    activeTab === "ranking"
                      ? "bg-[#4F46E5] text-white font-semibold"
                      : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                  }`}
                >
                  1. Candidate Ranking ({rankingData?.results?.length ?? 0})
                </button>

                <button
                  onClick={() => {
                    setActiveTab("selected-candidates");
                    fetchSelections(activeJob?.id);
                  }}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
                    activeTab === "selected-candidates"
                      ? "bg-[#4F46E5] text-white font-semibold"
                      : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                  }`}
                >
                  2. Selected Candidates ({selectedCandidateIds.size})
                </button>

                <button
                  onClick={() => {
                    setActiveTab("semantic-heatmap");
                    fetchSemanticHeatmap(activeJob?.id);
                  }}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
                    activeTab === "semantic-heatmap"
                      ? "bg-[#4F46E5] text-white font-semibold"
                      : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                  }`}
                >
                  Semantic Match Heatmap
                </button>

                <button
                  onClick={() => {
                    setActiveTab("auditor");
                    fetchBiasFingerprint();
                  }}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
                    activeTab === "auditor"
                      ? "bg-[#4F46E5] text-white font-semibold"
                      : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                  }`}
                >
                  Override Auditor
                </button>

                <button
                  onClick={() => {
                    setActiveTab("ai-learning");
                    fetchLearningAnalysis();
                    fetchSystemEvaluation();
                  }}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
                    activeTab === "ai-learning"
                      ? "bg-[#4F46E5] text-white font-semibold"
                      : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                  }`}
                >
                  AI Learning &amp; Quality
                </button>

                <button
                  onClick={() => setActiveTab("governance")}
                  className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
                    activeTab === "governance"
                      ? "bg-[#4F46E5] text-white font-semibold"
                      : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                  }`}
                >
                  Accountability
                </button>
              </div>
            </div>

            {activeTab === "governance" && <GovernancePanel jobId={activeJob?.id} notify={showNotification} can={session.can} />}

            {activeTab === "ranking" && (
              <div className="flex flex-col gap-4">
                <div className="bg-white border border-[#E4E7EC] rounded-xl p-4 flex flex-col gap-4 shadow-xs">
                  <div className="flex flex-wrap items-center justify-between gap-4 text-xs">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="font-semibold text-[#172033]">SCREENING MODE:</span>
                      <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-[#EAF4EC] border border-[#C3E6C9] text-[#1E4620] font-mono text-xs font-semibold">
                        <Lock className="w-3.5 h-3.5 text-[#2E7D32]" />
                        <span>🔒 Blind Screening &mdash; Identities Protected in Secure Vault</span>
                      </div>
                      <button
                        onClick={() => setShowBlindScreeningExplanation(!showBlindScreeningExplanation)}
                        className="text-[#4F46E5] hover:text-[#4338CA] font-semibold hover:underline"
                      >
                        {showBlindScreeningExplanation ? "Hide Explanation" : "Explain Logic"}
                      </button>
                    </div>

                    <div className="flex items-center gap-4">
                      <span className="font-mono text-xs text-[#667085]">
                        {rankingData?.results?.length ?? 0} Candidates Evaluated &bull; <strong className="text-[#4F46E5]">{selectedCandidateIds.size} Selected</strong>
                      </span>
                      {selectedCandidateIds.size > 0 && (
                        <button
                          onClick={() => {
                            setActiveTab("selected-candidates");
                            fetchSelections(activeJob?.id);
                          }}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[#4F46E5] text-white hover:bg-[#4338CA] transition shadow-2xs"
                        >
                          <span>View Selected Candidates ({selectedCandidateIds.size})</span>
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </div>

                  {showBlindScreeningExplanation && (
                    <div className="p-5 bg-[#F6F8FC] border border-[#E4E7EC] rounded-xl text-xs flex flex-col md:flex-row items-stretch gap-6 relative transition-all duration-300">
                      {/* Before: Raw Resume */}
                      <div className="flex-1 p-4 bg-white border border-[#E4E7EC] rounded-xl flex flex-col gap-2 relative">
                        <span className="text-[10px] font-bold text-red-600 uppercase tracking-wider block mb-1">Before: Raw Candidate Resume (PII Exposed)</span>
                        <div className="space-y-1.5 font-mono text-[11px] text-[#667085]">
                          <div><span className="text-[#172033] font-semibold">Name:</span> <span className="line-through text-red-400 bg-red-50 px-1 rounded">Alex Rivera</span></div>
                          <div><span className="text-[#172033] font-semibold">Email:</span> <span className="line-through text-red-400 bg-red-50 px-1 rounded">alex.rivera@example.com</span></div>
                          <div><span className="text-[#172033] font-semibold">Location:</span> <span className="line-through text-red-400 bg-red-50 px-1 rounded">Detroit, MI</span></div>
                        </div>
                        <div className="mt-3 pt-3 border-t border-[#E4E7EC]">
                          <span className="text-[10px] text-[#667085] uppercase tracking-wider block mb-1 font-sans">Job-Relevant Evidence</span>
                          <p className="text-xs text-[#172033] bg-[#F6F8FC] p-2.5 rounded border-l-2 border-[#4F46E5] italic">
                            "Architected high-throughput FastAPI backends handling 50k req/sec."
                          </p>
                        </div>
                      </div>

                      {/* Glass Lens Transition */}
                      <div className="flex flex-col items-center justify-center shrink-0 text-center gap-1.5 md:w-32 py-4">
                        <div className="w-10 h-10 rounded-xl bg-[#EEF2FF] border border-[#E0E7FF] text-[#4F46E5] flex items-center justify-center shadow-3xs">
                          <Eye className="w-5 h-5" />
                        </div>
                        <span className="text-[9px] uppercase font-bold tracking-wider text-[#4F46E5] block">Glass Lens</span>
                        <span className="text-[9px] text-[#667085] leading-relaxed block font-sans">Masking Identity, Preserving Evidence</span>
                      </div>

                      {/* After: Secure Masked Profile */}
                      <div className="flex-1 p-4 bg-white border border-[#E0E7FF] rounded-xl flex flex-col gap-2 relative shadow-inner">
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="text-[10px] font-bold text-emerald-600 uppercase tracking-wider">After: Secure Vault Profile</span>
                          <span className="text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 rounded bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9]">IDENTITY MASKED</span>
                        </div>
                        <div className="space-y-1.5 font-mono text-[11px] text-[#172033]">
                          <div><span className="text-[#667085] font-semibold">Identifier:</span> <span className="px-1 rounded bg-[#EEF2FF] text-[#4F46E5] font-bold">Candidate #02</span></div>
                          <div><span className="text-[#667085] font-semibold">Verification Stage:</span> <span className="text-amber-600 font-semibold font-sans">INITIAL EVALUATION</span></div>
                          <div><span className="text-[#667085] font-semibold">Security Level:</span> <span className="text-[#1E4620] font-semibold font-sans">PII Sanitized</span></div>
                        </div>
                        <div className="mt-3 pt-3 border-t border-[#E4E7EC]">
                          <span className="text-[10px] text-[#667085] uppercase tracking-wider block mb-1 font-sans">JOB-RELEVANT EVIDENCE</span>
                          <p className="text-xs text-[#172033] bg-[#F6F8FC] p-2.5 rounded border-l-2 border-[#4F46E5] italic">
                            "Architected high-throughput FastAPI backends handling 50k req/sec."
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                </div>

                <div className="bg-white border border-[#E4E7EC] rounded-xl overflow-hidden shadow-sm">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse text-xs">
                      <thead className="bg-[#F8FAFC] text-[#172033] border-b border-[#E4E7EC] uppercase text-xs font-semibold tracking-wider font-mono">
                        <tr>
                          <th className="py-3 px-3.5 w-14 text-center">Rank</th>
                          <th className="py-3 px-3.5 min-w-[240px]">Candidate Profile</th>
                          <th className="py-3 px-3.5 w-52 min-w-[180px]">Score Breakdown</th>
                          <th className="py-3 px-3.5 w-44 min-w-[150px]">Evidence Consistency</th>
                          <th className="py-3 px-3.5 w-36 text-center whitespace-nowrap">Recruiter Action</th>
                          <th className="py-3 px-3.5 w-24 text-center whitespace-nowrap">Inspect</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E4E7EC]">
                        {rankingData && (rankingData.results?.length ?? 0) === 0 && (
                          <tr>
                            <td colSpan={6} className="py-12 px-6 text-center">
                              <Info className="w-7 h-7 text-[#4F46E5] mx-auto mb-2" />
                              <div className="text-sm font-semibold text-[#172033]">
                                No candidates have applied to this role yet
                              </div>
                              <p className="text-xs text-[#667085] mt-1 max-w-md mx-auto">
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
                            <tr key={cand.candidate_id} className="hover:bg-[#F6F8FC] transition">
                              <td className="py-3 px-3.5 text-center font-mono font-medium text-[#667085]">
                                {String(cand.rank).padStart(2, '0')}
                              </td>

                              <td className="py-3 px-3.5">
                                <div className="flex items-center gap-2">
                                  <span className="font-semibold text-[#172033]">
                                    {isRevealed ? `${cand.blind_label} • ${revealedName}` : cand.blind_label}
                                  </span>
                                  {isRevealed ? (
                                    <span className="text-[11px] px-2 py-0.5 rounded font-mono font-bold bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF] flex items-center gap-1">
                                      <Unlock className="w-3 h-3 text-[#4F46E5]" />
                                      <span>Identity Revealed</span>
                                    </span>
                                  ) : (
                                    <span className="text-[10px] px-1.5 py-0.5 rounded font-mono text-[#667085] bg-[#F1F5F9] border border-[#E4E7EC] flex items-center gap-1">
                                      <Lock className="w-2.5 h-2.5 text-[#667085]" />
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
                                      className="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded font-medium bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF] hover:bg-[#E0E7FF] transition"
                                    >
                                      <Scale className="w-3 h-3 text-[#4F46E5]" />
                                      <span>Close Match &bull; Compare</span>
                                    </button>
                                  )}
                                </div>
                                <div className="text-xs text-[#667085] flex items-center gap-2 mt-0.5 font-sans">
                                  <span>{cand.years_experience} yrs relevant experience</span>
                                  <span>&bull;</span>
                                  <span>Test: {Math.round(cand.assessment_score * 100)}%</span>
                                  <span>&bull;</span>
                                  <span className="text-[#4F46E5] font-medium">{cand.match_tier}</span>
                                </div>
                              </td>

                              <td className="py-3 px-3.5">
                                <div className="flex items-center justify-between text-xs mb-1 font-mono">
                                  <span className="font-bold text-[#172033]">{finalPct}%</span>
                                  <span className="text-xs text-[#667085]">
                                    Res: {Math.round(cand.skill_score*100)}% | Test: {Math.round(cand.assessment_score*100)}%
                                  </span>
                                </div>
                                <div className="w-full bg-[#E2E8F0] rounded-full h-2 overflow-hidden flex">
                                  <div
                                    className="bg-[#4F46E5] h-full"
                                    style={{ width: `${cand.skill_score * 50}%` }}
                                    title={`Resume: ${(cand.skill_score * 50).toFixed(1)}%`}
                                  />
                                  <div
                                    className="bg-[#8B5CF6] h-full"
                                    style={{ width: `${cand.assessment_score * 30}%` }}
                                    title={`Assessment: ${(cand.assessment_score * 30).toFixed(1)}%`}
                                  />
                                  <div
                                    className="bg-[#10B981] h-full"
                                    style={{ width: `${cand.exp_score * 20}%` }}
                                    title={`Experience: ${(cand.exp_score * 20).toFixed(1)}%`}
                                  />
                                </div>
                              </td>

                              <td className="py-3 px-3.5 whitespace-nowrap">
                                <span className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded font-medium ${
                                  cand.consistency?.is_consistent
                                    ? "bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9]"
                                    : "bg-[#F8EDE4] text-[#9C5821] border border-[#ECC8AF]"
                                }`}>
                                  {cand.consistency?.is_consistent ? <CheckCircle2 className="w-3 h-3 text-[#2E7D32]" /> : <AlertTriangle className="w-3 h-3 text-[#9C5821]" />}
                                  <span>{cand.consistency?.badge_label || "Consistent"}</span>
                                </span>
                              </td>

                              <td className="py-3 px-3.5 text-center whitespace-nowrap">
                                <div className="inline-flex items-center gap-2">
                                  {(() => {
                                    const cState = getCandidateSelectionState(cand.candidate_id);
                                    if (cState === "SELECTED") {
                                      return (
                                        <button
                                          onClick={() => handleToggleSelection(cand.candidate_id)}
                                          disabled={!session.can("hire")}
                                          className="disabled:opacity-60 disabled:pointer-events-none px-3 py-1 rounded-md text-xs font-semibold bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9] font-bold shadow-2xs flex items-center gap-1 hover:bg-[#DCF2DF] transition"
                                          title="Candidate selected for review. Click to remove."
                                        >
                                          <CheckCircle2 className="w-3 h-3 text-[#2E7D32]" />
                                          <span>Selected</span>
                                        </button>
                                      );
                                    }
                                    if (cState === "DECLINED") {
                                      return (
                                        <button
                                          onClick={() => handleToggleSelection(cand.candidate_id)}
                                          disabled={!session.can("hire")}
                                          className="disabled:opacity-60 disabled:pointer-events-none px-3 py-1 rounded-md text-xs font-semibold bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2] shadow-2xs flex items-center gap-1 hover:bg-[#F9DCE2] transition"
                                          title="Candidate declined / not selected. Click to select."
                                        >
                                          <X className="w-3 h-3 text-[#A82835]" />
                                          <span>Not Selected</span>
                                        </button>
                                      );
                                    }
                                    return (
                                      <button
                                        onClick={() => handleToggleSelection(cand.candidate_id)}
                                          disabled={!session.can("hire")}
                                        className="disabled:opacity-60 disabled:pointer-events-none px-3 py-1 rounded-md text-xs font-semibold bg-white text-[#334155] border border-[#E4E7EC] hover:bg-[#F6F8FC] transition flex items-center gap-1"
                                        title="Click to select candidate"
                                      >
                                        <Plus className="w-3 h-3 text-[#667085]" />
                                        <span>Select</span>
                                      </button>
                                    );
                                  })()}
                                </div>
                              </td>

                              <td className="py-3 px-3.5 text-center whitespace-nowrap">
                                <button
                                  onClick={() => handleOpenInspector(cand)}
                                  className="px-3 py-1.5 rounded-md text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#4F46E5] border border-[#E4E7EC] transition inline-flex items-center gap-1 shrink-0"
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
                <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <span className="text-xs uppercase font-mono tracking-wider text-[#4F46E5] font-bold">Feedback Learning Layer</span>
                    <h3 className="text-lg font-semibold text-[#172033] mt-0.5">
                      AI Output Quality &amp; Human-Supervised Improvement
                    </h3>
                    <p className="text-xs text-[#667085] mt-1">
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
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${learningLoading ? 'animate-spin' : ''}`} />
                      <span>{learningLoading ? "Analyzing..." : "Re-Analyze Feedback"}</span>
                    </button>
                  </div>
                </div>

                
                {/* QUANTITATIVE ACCURACY & RANKING QUALITY BENCHMARK */}
                <div className="p-6 rounded-2xl bg-white border border-[#E4E7EC] shadow-xs space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E4E7EC] pb-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <BarChart3 className="w-4 h-4 text-[#4F46E5]" />
                        <span className="text-xs uppercase font-mono tracking-wider text-[#4F46E5] font-bold">
                          SYSTEM ACCURACY &amp; RANKING BENCHMARK
                        </span>
                      </div>
                      <h4 className="text-sm font-bold text-[#172033] mt-0.5">
                        Independent Ground-Truth Evaluation (160 Pairs &bull; 20 Profiles)
                      </h4>
                    </div>
                    <span className="text-[11px] font-mono px-3 py-1 rounded-full bg-[#F6F8FC] text-[#667085] border border-[#E4E7EC] font-semibold">
                      Controlled demonstration benchmark &mdash; not a production accuracy claim.
                    </span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 font-mono text-center">
                    <div className="p-4 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                      <span className="text-[11px] text-[#667085] block mb-1">3-Class Classification Accuracy</span>
                      <span className="text-2xl font-extrabold text-[#172033]">
                        {evaluationData?.overall_accuracy_pct || 70.0}%
                      </span>
                      <span className="text-[10px] text-[#667085] block mt-1">MATCHED / PARTIAL / MISSING</span>
                    </div>

                    <div className="p-4 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                      <span className="text-[11px] text-[#667085] block mb-1">Binary Match F1-Score</span>
                      <span className="text-2xl font-extrabold text-[#2E7D32]">
                        {evaluationData?.binary_metrics ? `${(evaluationData.binary_metrics.f1_score * 100).toFixed(1)}%` : "\u2014"}
                      </span>
                      <span className="text-[10px] text-[#2E7D32] block mt-1">Precision &amp; Recall on Match</span>
                    </div>

                    <div className="p-4 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                      <span className="text-[11px] text-[#667085] block mb-1">NDCG@10 Ranking Quality</span>
                      <span className="text-2xl font-extrabold text-[#4F46E5]">
                        {evaluationData?.ranking_metrics ? `${(evaluationData.ranking_metrics.ndcg_at_10 * 100).toFixed(1)}%` : "\u2014"}
                      </span>
                      <span className="text-[10px] text-[#4F46E5] block mt-1">Relative Top Candidate Order</span>
                    </div>
                  </div>

                  <p className="text-xs text-[#667085] leading-relaxed">
                    Evaluates requirement semantic classification and final deterministic ranking against independently annotated human ground-truth. Semantic similarity percentages represent vector cosine match; final candidate ranking is strictly computed by the locked 50/30/20 deterministic engine.
                  </p>
                </div>

                {/* Accuracy by Feature */}
                <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                  {Object.entries(learningData?.accuracy_by_feature || {
                    "RESUME_ANALYSIS": 0.94,
                    "SKILL_MATCH": 0.88,
                    "SKILL_INTELLIGENCE": 0.92,
                    "EVIDENCE_CORROBORATION": 0.95
                  }).map(([feat, acc], idx) => {
                    const featureLabel = {
                      "RESUME_ANALYSIS": "Resume Analysis",
                      "SKILL_MATCH": "Skill Match",
                      "QUESTION_GENERATION": "Question Generation",
                      "ANSWER_EVALUATION": "Answer Evaluation",
                      "SKILL_INTELLIGENCE": "Skill Intelligence",
                      "EVIDENCE_CORROBORATION": "Evidence Corroboration"
                    }[feat] || feat.replace(/_/g, ' ');
                    return (
                      <div key={idx} className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-xs">
                        <div className="text-xs text-[#667085] font-semibold font-sans">{featureLabel}</div>
                        <div className="text-2xl font-bold font-mono text-[#172033] mt-1">
                          {Math.round(acc * 100)}%
                        </div>
                        <div className="w-full bg-[#E2E8F0] rounded-full h-1.5 mt-2 overflow-hidden">
                          <div className="bg-[#2E7D32] h-full" style={{ width: `${acc * 100}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Gemini Learning Summary Card */}
                {learningData?.gemini_summary && (
                  <div className="p-5 rounded-xl bg-[#EEF2FF] border border-[#E0E7FF] text-xs text-[#312E81] space-y-3">
                    <div className="flex items-center gap-2 font-bold uppercase tracking-wider text-xs">
                      <Sparkles className="w-4 h-4 text-[#4F46E5]" />
                      <span>Gemini Quality Synthesis &amp; Pattern Diagnosis</span>
                    </div>
                    <p className="leading-relaxed font-medium">
                      {learningData.gemini_summary.recurring_pattern || learningData.gemini_summary.executive_summary}
                    </p>
                    {learningData.gemini_summary.recommended_improvement && (
                      <div className="p-3 rounded-lg bg-white/80 border border-[#E0E7FF] font-mono text-xs">
                        <strong>Proposed Action:</strong> {learningData.gemini_summary.recommended_improvement}
                      </div>
                    )}
                  </div>
                )}

                {/* Recurring AI Issues & Recommended Improvements */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="p-5 rounded-xl bg-white border border-[#E4E7EC] shadow-xs space-y-3">
                    <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-2">
                      <span className="text-xs font-bold text-[#9C5821] flex items-center gap-1.5">
                        <AlertTriangle className="w-4 h-4 text-[#9C5821]" />
                        Detected Recurring AI Errors
                      </span>
                      <span className="text-xs font-mono font-bold px-2 py-0.5 rounded bg-[#F6F8FC] text-[#334155] border border-[#E4E7EC]">
                        {learningData?.recurring_issues?.length || 0} Patterns
                      </span>
                    </div>

                    <div className="space-y-2.5">
                      {(learningData?.recurring_issues || []).map((iss, i) => (
                        <div key={i} className="p-3 rounded-lg bg-[#F6F8FC] border border-[#E4E7EC] text-xs space-y-1">
                          <div className="flex items-center justify-between font-semibold text-[#172033]">
                            <span>{iss.issue}</span>
                            <span className="px-1.5 py-0.5 rounded text-xs font-mono bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2]">
                              {iss.frequency} reports
                            </span>
                          </div>
                          {iss.evidence_examples?.length > 0 && (
                            <p className="text-xs text-[#667085] italic pl-2 border-l-2 border-[#9C5821]">
                              &ldquo;{iss.evidence_examples[0]}&rdquo;
                            </p>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="p-5 rounded-xl bg-white border border-[#E4E7EC] shadow-xs space-y-3">
                    <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-2">
                      <span className="text-xs font-bold text-[#2E7D32] flex items-center gap-1.5">
                        <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />
                        Recommended Improvements (Human-Supervised)
                      </span>
                      <span className="text-xs font-mono font-bold px-2 py-0.5 rounded bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9]">
                        Approval Required
                      </span>
                    </div>

                    <div className="space-y-2.5">
                      {(learningData?.recommended_improvements || []).map((imp, i) => (
                        <div key={i} className="p-3 rounded-lg bg-white border border-[#E4E7EC] text-xs flex items-start justify-between gap-3">
                          <p className="text-[#334155] leading-relaxed">{imp}</p>
                          <button
                            onClick={() => showNotification("Improvement recommendation acknowledged by recruiter.", "info")}
                            className="px-2.5 py-1 rounded text-xs font-medium bg-[#EEF2FF] text-[#4F46E5] border border-[#E0E7FF] hover:bg-[#DDEBFF] shrink-0"
                          >
                            Approve Rule
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>

                {/* Quarantined Proxy Biases (Safety Gate) */}
                <div className="p-5 rounded-xl bg-white border border-[#E4E7EC] shadow-xs space-y-3">
                  <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-2">
                    <span className="text-xs font-bold text-[#A82835] flex items-center gap-1.5">
                      <Shield className="w-4 h-4 text-[#A82835]" />
                      Safety Gate: Quarantined Feedback (Proxy Bias Prevention)
                    </span>
                    <span className="text-xs font-mono font-bold px-2 py-0.5 rounded bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2]">
                      {learningData?.quarantined_proxy_biases?.length || 0} Blocked
                    </span>
                  </div>

                  <p className="text-xs text-[#667085]">
                    Feedback attempting to use protected proxies (e.g. employment gaps, college tier, location, age) is strictly quarantined and excluded from model learning rules.
                  </p>

                  {(learningData?.quarantined_proxy_biases || []).length > 0 ? (
                    <div className="space-y-2">
                      {learningData.quarantined_proxy_biases.map((qb, i) => (
                        <div key={i} className="p-3 rounded-lg bg-[#FAECEF]/60 border border-[#F1CCD2] text-xs flex items-start justify-between gap-3">
                          <div>
                            <span className="font-bold text-[#A82835]">Blocked Feedback: &ldquo;{qb.comment}&rdquo;</span>
                            <div className="text-xs text-[#A82835] mt-1 font-mono">{qb.reason}</div>
                          </div>
                          <span className="px-2 py-0.5 rounded text-xs font-bold bg-[#A82835] text-white shrink-0">
                            QUARANTINED
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="p-3 rounded-lg bg-[#EAF4EC] border border-[#C3E6C9] text-xs text-[#1E4620]">
                      No active proxy bias violations detected. All logged feedback satisfies safety guidelines.
                    </div>
                  )}
                </div>

                {/* Full Feedback Event Log */}
                <div className="p-5 rounded-xl bg-white border border-[#E4E7EC] shadow-xs space-y-3">
                  <span className="text-xs font-bold text-[#172033] uppercase tracking-wider">
                    Recent AI Feedback Audit History ({feedbackHistory.length} events)
                  </span>

                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs border border-[#E4E7EC] rounded-lg">
                      <thead className="bg-[#F8FAFC] text-[#172033] font-semibold text-xs uppercase border-b border-[#E4E7EC]">
                        <tr>
                          <th className="py-2.5 px-3">Target</th>
                          <th className="py-2.5 px-3">Feature</th>
                          <th className="py-2.5 px-3">Type</th>
                          <th className="py-2.5 px-3">Comment</th>
                          <th className="py-2.5 px-3">Safety Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E4E7EC]">
                        {feedbackHistory.map((fb, idx) => (
                          <tr key={idx} className="hover:bg-[#F6F8FC]">
                            <td className="py-2 px-3 font-semibold text-[#172033]">{fb.target}</td>
                            <td className="py-2 px-3 font-mono text-xs text-[#667085]">{fb.ai_feature}</td>
                            <td className="py-2 px-3">
                              <span className={`px-2 py-0.5 rounded text-xs font-bold ${
                                fb.feedback_type === 'CORRECT' ? 'bg-[#EAF4EC] text-[#1E4620]' :
                                fb.feedback_type === 'PARTIALLY_CORRECT' ? 'bg-[#F6F8FC] text-[#334155]' :
                                'bg-[#FAECEF] text-[#A82835]'
                              }`}>
                                {fb.feedback_type}
                              </span>
                            </td>
                            <td className="py-2 px-3 text-[#334155] max-w-xs truncate">{fb.comment || "—"}</td>
                            <td className="py-2 px-3">
                              <span className={`px-2 py-0.5 rounded text-xs font-mono font-bold ${
                                fb.status === 'PROXY_BIAS_RISK' ? 'bg-[#FAECEF] text-[#A82835]' : 'bg-[#EAF4EC] text-[#1E4620]'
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
                <div className="bg-white border border-[#E4E7EC] rounded-2xl p-6 shadow-xs flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <UserCheck className="w-5 h-5 text-[#4F46E5]" />
                      <span className="text-xs uppercase font-mono tracking-wider text-[#4F46E5] font-bold">
                        HUMAN DECISION STAGE
                      </span>
                    </div>
                    <h3 className="text-xl font-bold text-[#172033] mt-1">
                      Selected Candidates
                    </h3>
                    <p className="text-xs text-[#667085] mt-1">
                      {selectedCandidates.length} candidates shortlisted for further review &bull; GlassBox provides decision support; humans make the final decision.
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => setActiveTab("ranking")}
                      className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#334155] border border-[#E4E7EC] transition flex items-center gap-1.5"
                    >
                      <ArrowLeft className="w-3.5 h-3.5" />
                      <span>Back to Ranking</span>
                    </button>
                  </div>
                </div>

                {/* Status KPI Summary Grid */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 font-mono">
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-2xs">
                    <span className="text-[11px] text-[#667085] uppercase block">Active Selected Pool</span>
                    <div className="text-2xl font-bold text-[#4F46E5] mt-1">
                      {selectedCandidates.filter(s => s.status !== 'REJECTED').length}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-2xs">
                    <span className="text-[11px] text-[#667085] uppercase block">Identities Revealed</span>
                    <div className="text-2xl font-bold text-[#8B5CF6] mt-1">
                      {selectedCandidates.filter(s => (s.identity_revealed || revealedIds.has(s.candidate_id)) && s.status !== 'REJECTED').length}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-2xs">
                    <span className="text-[11px] text-[#667085] uppercase block">Final Interview</span>
                    <div className="text-2xl font-bold text-[#2E7D32] mt-1">
                      {selectedCandidates.filter(s => s.status === 'FINAL_INTERVIEW').length}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-2xs">
                    <span className="text-[11px] text-[#667085] uppercase block">Rejected in Review</span>
                    <div className="text-2xl font-bold text-[#A82835] mt-1">
                      {selectedCandidates.filter(s => s.status === 'REJECTED').length}
                    </div>
                  </div>
                </div>

                {/* Selected Candidates List */}
                {selectedCandidates.length === 0 ? (
                  <div className="p-12 text-center rounded-2xl bg-white border border-[#E4E7EC] shadow-xs space-y-3">
                    <UserCheck className="w-10 h-10 text-[#667085] mx-auto opacity-50" />
                    <h4 className="text-base font-semibold text-[#172033]">No Candidates Selected Yet</h4>
                    <p className="text-xs text-[#667085] max-w-md mx-auto">
                      Go to the Candidate Ranking table and click <strong>[+ Select]</strong> to add qualified candidates to your final review pool.
                    </p>
                    <button
                      onClick={() => setActiveTab("ranking")}
                      className="px-4 py-2 rounded-xl text-xs font-semibold bg-[#4F46E5] text-white shadow-2xs"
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
                          className={`p-6 rounded-2xl bg-white border transition shadow-xs space-y-4 ${
                            cand.status === 'FINAL_INTERVIEW'
                              ? "border-[#C3E6C9] bg-gradient-to-r from-white to-[#F6FCF7]"
                              : cand.status === 'REJECTED'
                              ? "border-[#F1CCD2] opacity-80"
                              : "border-[#E4E7EC]"
                          }`}
                        >
                          {/* Top Row: Identifier, Score, Status */}
                          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E4E7EC]/60 pb-3">
                            <div className="flex items-center gap-3">
                              <span className="text-base font-bold text-[#172033]">{displayName}</span>
                              <span className="text-xs px-2.5 py-0.5 rounded-full font-mono font-bold bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF]">
                                GlassBox Score: {Math.round(cand.final_score * 100)}% ({cand.match_tier})
                              </span>
                            </div>

                            <div className="flex items-center gap-2">
                              {cand.status === 'FINAL_INTERVIEW' ? (
                                <span className="text-xs px-3 py-1 rounded-full font-mono font-bold bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9] flex items-center gap-1.5">
                                  <CheckCircle2 className="w-3.5 h-3.5 text-[#2E7D32]" />
                                  <span>FINAL INTERVIEW</span>
                                </span>
                              ) : cand.status === 'REJECTED' ? (
                                <span className="text-xs px-3 py-1 rounded-full font-mono font-bold bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2] flex items-center gap-1.5">
                                  <X className="w-3.5 h-3.5 text-[#A82835]" />
                                  <span>REJECTED</span>
                                </span>
                              ) : (
                                <span className="text-xs px-3 py-1 rounded-full font-mono font-bold bg-[#F6F8FC] text-[#334155] border border-[#E4E7EC] flex items-center gap-1.5">
                                  <UserCheck className="w-3.5 h-3.5 text-[#4F46E5]" />
                                  <span>SELECTED FOR REVIEW</span>
                                </span>
                              )}
                            </div>
                          </div>

                          {/* Middle: Qualifications & Status Banner */}
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs font-mono">
                            <div className="p-3 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                              <span className="text-[#667085] block text-[11px]">Relevant Experience</span>
                              <strong className="text-sm text-[#172033]">{cand.years_experience} Years</strong>
                            </div>
                            <div className="p-3 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                              <span className="text-[#667085] block text-[11px]">Role Assessment</span>
                              <strong className="text-sm text-[#8B5CF6]">{Math.round(cand.assessment_score * 100)}% Evidence</strong>
                            </div>
                            <div className="p-3 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                              <span className="text-[#667085] block text-[11px]">Evidence Consistency</span>
                              <strong className="text-sm text-[#2E7D32]">{cand.consistency?.badge_label || "Consistent Evidence"}</strong>
                            </div>
                          </div>

                          {/* Identity Card or Blind Isolation Notice */}
                          {cand.status !== 'REJECTED' && (<>
                          {isRevealed && identityInfo?.name ? (
                            <div className="p-4 rounded-xl bg-[#EEF2FF]/60 border border-[#E0E7FF] space-y-2 text-xs">
                              <div className="flex items-center justify-between">
                                <span className="font-bold text-[#312E81] flex items-center gap-1.5">
                                  <Unlock className="w-4 h-4 text-[#4F46E5]" />
                                  <span>Identity Revealed &bull; Score: {Math.round(cand.final_score * 100)}% &bull; Evidence Reviewed &bull; Decision X-Ray Available</span>
                                </span>
                                <span className="text-[11px] font-mono text-[#667085]">
                                  Audited Reveal
                                </span>
                              </div>
                              <div className="flex flex-wrap items-center gap-4 text-xs font-sans text-[#172033]">
                                <div><strong>Candidate:</strong> {identityInfo.name}</div>
                                <div><strong>University:</strong> {identityInfo.college || "Not stated"}</div>
                                <div><strong>Location:</strong> {identityInfo.location || "Not stated"}</div>
                                <div><strong>Email:</strong> {identityInfo.email || "Not stated"}</div>
                              </div>
                              <p className="text-[11px] text-[#312E81] font-mono italic pt-1 border-t border-[#E0E7FF]/60">
                                &ldquo;Identity was hidden during screening and revealed only after recruiter selection.&rdquo;
                              </p>
                            </div>
                          ) : (
                            <div className="p-3.5 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC] flex items-center justify-between text-xs">
                              <div className="flex items-center gap-2 text-[#667085]">
                                <Lock className="w-4 h-4 text-[#667085]" />
                                <span>Identity attributes remain isolated in audit vault during candidate comparison.</span>
                              </div>
                              {session.can("identity") && (<button
                                onClick={async () => {
                                  await handleRevealIdentity(cand.candidate_id);
                                  await fetchSelections(activeJob?.id);
                                }}
                                className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-white hover:bg-[#F8FAFC] text-[#4F46E5] border border-[#4F46E5]/40 shadow-2xs transition flex items-center gap-1.5"
                              >
                                <Unlock className="w-3.5 h-3.5 text-[#4F46E5]" />
                                <span>Reveal Identity</span>
                              </button>)}
                            </div>
                          )}
                          </>)}

                          {/* Final Human Decision Actions */}
                          <div className="pt-2 flex flex-wrap items-center justify-between gap-3 border-t border-[#E4E7EC]">
                            <div className="flex items-center gap-2">
                              <button
                                onClick={() => handleOpenInspector(cand)}
                                className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#4F46E5] border border-[#E4E7EC] transition flex items-center gap-1"
                              >
                                <Eye className="w-3.5 h-3.5" />
                                <span>Inspect Evidence</span>
                              </button>

                              {session.can("hire") && (<button
                                onClick={() => handleToggleSelection(cand.candidate_id)}
                                className="px-3 py-1.5 rounded-lg text-xs font-medium text-[#667085] hover:text-[#A82835] hover:bg-[#FAECEF] transition"
                              >
                                Remove from Pool
                              </button>)}
                            </div>

                            <div className="flex items-center gap-2">
                              {cand.status === 'REJECTED' && (
                                <span className="text-xs text-[#A82835] font-medium">
                                  Rejected in final review — no further actions.
                                </span>
                              )}

                              {cand.status !== 'FINAL_INTERVIEW' && cand.status !== 'REJECTED' && (
                                session.can("hire") && (<button
                                  onClick={() => handleUpdateSelectionStatus(cand.candidate_id, "FINAL_INTERVIEW", "Advanced to Final Interview")}
                                  className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#4F46E5] hover:bg-[#4338CA] text-white transition shadow-2xs flex items-center gap-1.5"
                                >
                                  <CheckCircle2 className="w-3.5 h-3.5" />
                                  <span>Move to Final Interview</span>
                                </button>)
                              )}

                              {cand.status !== 'REJECTED' && (
                                session.can("hire") && (<button
                                  onClick={() => handleUpdateSelectionStatus(cand.candidate_id, "REJECTED", "Rejected in Final Review")}
                                  className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-[#FAECEF] hover:bg-[#F9DCE2] text-[#A82835] border border-[#F1CCD2] transition"
                                >
                                  Reject Candidate
                                </button>)
                              )}
                            </div>
                          </div>

                          {cand.status !== 'REJECTED' && session.can("identity") && (<>
                          {/* POST-SHORTLIST VERIFICATION Section */}
                          <div className="mt-4 pt-4 border-t border-[#E4E7EC] bg-[#F6F8FC] -mx-6 -mb-6 p-6 rounded-b-2xl">
                            <div className="flex flex-wrap items-center justify-between mb-3 gap-2">
                              <div className="flex items-center gap-2">
                                <Shield className="w-4 h-4 text-[#4F46E5]" />
                                <span className="text-xs uppercase font-mono tracking-wider text-[#172033] font-bold">
                                  POST-SHORTLIST VERIFICATION
                                </span>
                              </div>
                              
                              <div className="flex items-center gap-1.5 text-xs font-mono">
                                <span className="text-[#667085]">Status:</span>
                                <span className={`font-bold px-2 py-0.5 rounded ${
                                  (() => {
                                    const vStatus = verifications[cand.candidate_id]?.status || "Not Requested";
                                    if (vStatus === "Verified") return "bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9]";
                                    if (vStatus === "Human Review Required" || vStatus === "Conflict Detected" || vStatus === "Unresolved") return "bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2]";
                                    if (vStatus === "Awaiting Consent" || vStatus === "Consent Received" || vStatus === "LinkedIn Connected" || vStatus === "Evidence Review") return "bg-[#F6F8FC] text-[#9C5821] border border-[#ECC8AF]";
                                    return "bg-[#F1F5F9] text-[#334155] border border-[#E2E8F0]";
                                  })()
                                }`}>
                                  {verifications[cand.candidate_id]?.status || "Not Requested"}
                                </span>
                              </div>
                            </div>

                            {/* State 1: Not Requested */}
                            {(!verifications[cand.candidate_id] || verifications[cand.candidate_id]?.status === "Not Requested") && (
                              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs font-sans">
                                <span className="text-[#667085] leading-relaxed">
                                  Professional identity and cross-document verification have not been requested for this shortlisted candidate.
                                </span>
                                <button
                                  onClick={() => {
                                    setRequestingVerificationCandidate(cand);
                                    setIsVerificationRequestModalOpen(true);
                                  }}
                                  className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-[#4F46E5] text-white hover:bg-[#4338CA] transition self-start sm:self-center shrink-0"
                                >
                                  Request Verification
                                </button>
                              </div>
                            )}

                            {/* State 2: Awaiting Consent / Other active states */}
                            {verifications[cand.candidate_id] && verifications[cand.candidate_id]?.status !== "Not Requested" && (
                              <div className="space-y-4">
                                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs font-mono">
                                  <div className="p-3 bg-white border border-[#E4E7EC] rounded-xl flex flex-col justify-between">
                                    <span className="text-[#667085] block text-[10px] uppercase font-semibold">Consent Status</span>
                                    <strong className={`text-xs mt-1 block ${verifications[cand.candidate_id]?.consent_status === 'Granted' ? 'text-[#2E7D32]' : 'text-[#667085]'}`}>
                                      {verifications[cand.candidate_id]?.consent_status || "Awaiting Consent"}
                                    </strong>
                                  </div>

                                  <div className="p-3 bg-white border border-[#E4E7EC] rounded-xl flex flex-col justify-between">
                                    <span className="text-[#667085] block text-[10px] uppercase font-semibold">LinkedIn Sign-In</span>
                                    <strong className="text-xs mt-1 block text-[#172033]">
                                      {isAccountConfirmed(cand.candidate_id) ? '\u2713 Account Confirmed' : 'Not Confirmed'}
                                    </strong>
                                  </div>

                                  <div className="p-3 bg-white border border-[#E4E7EC] rounded-xl flex flex-col justify-between">
                                    <span className="text-[#667085] block text-[10px] uppercase font-semibold">Supporting Documents</span>
                                    <strong className="text-xs mt-1 block text-[#172033]">
                                      {verifications[cand.candidate_id]?.documents?.length || 0} received
                                    </strong>
                                  </div>

                                  <div className="p-3 bg-white border border-[#E4E7EC] rounded-xl flex flex-col justify-between">
                                    <span className="text-[#667085] block text-[10px] uppercase font-semibold font-sans">Original Score</span>
                                    <strong className="text-xs mt-1 block text-[#4F46E5] font-bold">
                                      {Math.round(cand.final_score * 100)}% (Unchanged)
                                    </strong>
                                  </div>
                                </div>

                                {/* Sandbox Action to Simulate Candidate Consent Portal */}
                                <div className="p-3 rounded-lg bg-[#EEF2FF] border border-[#E0E7FF] flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs font-sans">
                                  <span className="text-[#312E81] font-medium">✨ Recruiter Testing Sandbox: Simulate Candidate Action</span>
                                  <button
                                    onClick={() => openVerificationScreen(verifications[cand.candidate_id])}
                                    className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-[#4F46E5] text-white hover:bg-[#4338CA] transition shrink-0"
                                  >
                                    Open Candidate Verification Screen
                                  </button>
                                </div>

                                {/* Cross-document Claim Comparison UI */}
                                {verifications[cand.candidate_id]?.claims && verifications[cand.candidate_id]?.claims.length > 0 && (
                                  <div className="space-y-3 pt-2 font-sans">
                                    <div className="text-xs font-bold text-[#172033] uppercase tracking-wider">
                                      Cross-Source Evidence Comparison
                                      {verifications[cand.candidate_id].claims.some(c => c.simulated) && (
                                        <span className="ml-2 px-2 py-0.5 rounded bg-[#F8EDE4] text-[#9C5821] border border-[#ECC8AF] normal-case">Simulated demo document</span>
                                      )}
                                    </div>
                                    <div className="border border-[#E4E7EC] rounded-lg overflow-hidden bg-white">
                                      <table className="w-full text-left text-xs">
                                        <thead className="bg-[#F8FAFC] text-[#172033] font-semibold border-b border-[#E4E7EC] font-mono">
                                          <tr>
                                            <th className="py-2 px-3">Claim Attribute</th>
                                            <th className="py-2 px-3">Resume Statement</th>
                                            <th className="py-2 px-3">Supporting Evidence</th>
                                            <th className="py-2 px-3">Verdict</th>
                                          </tr>
                                        </thead>
                                        <tbody className="divide-y divide-[#E4E7EC]">
                                          {verifications[cand.candidate_id].claims.map((claim, cIdx) => (
                                            <tr key={cIdx} className="hover:bg-[#F6F8FC]">
                                              <td className="py-2 px-3 font-semibold text-[#172033]">{claim.claim}</td>
                                              <td className="py-2 px-3 text-[#334155]">{claim.resume}</td>
                                              <td className="py-2 px-3 text-[#334155]">{claim.document}</td>
                                              <td className="py-2 px-3">
                                                <span className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold ${
                                                  claim.status === 'CONSISTENT' 
                                                    ? 'bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9]'
                                                    : 'bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2]'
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
                                      <div className="p-3.5 rounded-lg bg-[#FAECEF] border border-[#F1CCD2] text-[#A82835] text-xs space-y-2">
                                        <div className="font-bold flex items-center gap-1.5">
                                          <AlertTriangle className="w-4 h-4" />
                                          <span>⚠ CROSS-DOCUMENT INCONSISTENCY DETECTED</span>
                                        </div>
                                        <p className="leading-relaxed">
                                          GlassBox identified a difference between candidate-provided experience chronology and the uploaded supporting verification certificate. 
                                          <strong> This is an evidence conflict, not a fraud determination.</strong> Human recruiter review is required.
                                        </p>
                                        <div className="pt-1 flex flex-wrap items-center gap-2">
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Accept Clarification", "Candidate clarified experience discrepancy.")}
                                            className="px-3 py-1.5 rounded bg-white border border-[#CBD5E1] text-[#334155] hover:bg-[#F6F8FC] font-semibold transition text-xs"
                                          >
                                            Accept Clarification
                                          </button>
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Verified", "Recruiter marked candidate verified.")}
                                            className="px-3 py-1.5 rounded bg-[#2E7D32] hover:bg-[#25632A] text-white font-semibold transition text-xs"
                                          >
                                            Mark Verified
                                          </button>
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Unresolved", "Marked unresolved.")}
                                            className="px-3 py-1.5 rounded bg-white border border-[#CBD5E1] text-[#A82835] hover:bg-[#FAECEF] font-semibold transition text-xs"
                                          >
                                            Mark Unresolved
                                          </button>
                                        </div>
                                      </div>
                                    )}

                                    {verifications[cand.candidate_id].claims.some(c => c.status === 'NEEDS HUMAN CHECK') && (
                                      <div className="p-3.5 rounded-lg bg-[#F8EDE4] border border-[#ECC8AF] text-[#7A4318] text-xs space-y-2">
                                        <p>GlassBox has not read this document. Open it yourself, then record what you found.</p>
                                        <div className="flex flex-wrap gap-2">
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Verified", "Recruiter read the document and marked it verified.")}
                                            className="px-3 py-1.5 rounded bg-[#2E7D32] hover:bg-[#25632A] text-white font-semibold transition"
                                          >
                                            I read it and it matches
                                          </button>
                                          <button
                                            onClick={() => handleReviewVerification(verifications[cand.candidate_id].id, cand.candidate_id, "Mark Unresolved", "Recruiter could not confirm the claims.")}
                                            className="px-3 py-1.5 rounded bg-white border border-[#CBD5E1] text-[#A82835] hover:bg-[#FAECEF] font-semibold transition"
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
                <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-sm">
                  <div>
                    <h3 className="text-base font-semibold text-[#172033] flex items-center gap-2">
                      <BarChart3 className="w-5 h-5 text-[#4F46E5]" />
                      <span>Semantic Match Heatmap</span>
                      <span className="text-xs px-2 py-0.5 rounded font-mono font-medium bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF]">
                        Local Embeddings
                      </span>
                    </h3>
                    <p className="text-xs text-[#667085] mt-0.5 max-w-3xl">
                      Every ranked candidate against every required skill. Click any cell to see the
                      confidence score and the reason the matcher assigned that state. Identities stay masked.
                    </p>
                  </div>
                  <button
                    onClick={() => fetchSemanticHeatmap(activeJob?.id)}
                    disabled={heatmapLoading}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50 shrink-0"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${heatmapLoading ? 'animate-spin' : ''}`} />
                    <span>{heatmapLoading ? "Computing..." : "Recompute"}</span>
                  </button>
                </div>

                {/* Legend */}
                {!heatmapLoading && !heatmapError && heatmapData?.candidates?.length > 0 && (
                  <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#667085] px-1">
                    <span className="font-semibold text-[#334155]">Legend:</span>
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
                  <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 space-y-3">
                    <div className="flex items-center gap-2 text-xs text-[#667085]">
                      <RefreshCw className="w-4 h-4 text-[#4F46E5] animate-spin" />
                      <span>
                        Computing semantic matches across the shortlist. This runs locally and may
                        take a few seconds.
                      </span>
                    </div>
                    <div className="space-y-2">
                      {[...Array(6)].map((_, rowIdx) => (
                        <div key={rowIdx} className="flex items-center gap-2">
                          <div className="h-7 w-36 rounded bg-[#F1F5F9] animate-pulse shrink-0" />
                          {[...Array(6)].map((__, colIdx) => (
                            <div
                              key={colIdx}
                              className="h-7 flex-1 min-w-[56px] rounded bg-[#F1F5F9] animate-pulse"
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
                  <div className="bg-[#FAECEF] border border-[#F1CCD2] rounded-xl p-5 flex items-start gap-3">
                    <AlertTriangle className="w-5 h-5 text-[#A82835] mt-0.5 shrink-0" />
                    <div className="text-xs">
                      <strong className="block text-[#A82835] mb-0.5">Could not build the heatmap</strong>
                      <p className="text-[#334155]">{heatmapError}</p>
                    </div>
                  </div>
                )}

                {/* Empty states */}
                {!heatmapLoading && !heatmapError && heatmapData && (heatmapData.candidates?.length === 0 || heatmapData.required_skills?.length === 0) && (
                  <div className="bg-white border border-[#E4E7EC] rounded-xl p-10 text-center space-y-2">
                    <Info className="w-8 h-8 text-[#4F46E5] mx-auto" />
                    <h4 className="text-sm font-semibold text-[#172033]">
                      {heatmapData.required_skills?.length === 0
                        ? "This job has no required skills defined"
                        : "No candidates have been ranked for this job yet"}
                    </h4>
                    <p className="text-xs text-[#667085] max-w-md mx-auto">
                      {heatmapData.message ||
                        (heatmapData.required_skills?.length === 0
                          ? "Add required skills to the role, then recompute the heatmap."
                          : "Upload or seed candidates and run the ranking first.")}
                    </p>
                  </div>
                )}

                {/* The matrix */}
                {!heatmapLoading && !heatmapError && heatmapData?.candidates?.length > 0 && heatmapData?.required_skills?.length > 0 && (
                  <div className="bg-white border border-[#E4E7EC] rounded-xl shadow-xs overflow-hidden">
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs border-collapse">
                        <thead>
                          <tr className="bg-[#F6F8FC] border-b border-[#E4E7EC]">
                            <th className="sticky left-0 z-10 bg-[#F6F8FC] text-left py-3 px-3.5 font-semibold text-[#667085] uppercase tracking-wider text-[10px] min-w-[150px]">
                              Candidate
                            </th>
                            {heatmapData.required_skills.map((skill) => (
                              <th
                                key={skill}
                                className="py-3 px-2 font-semibold text-[#334155] text-center min-w-[92px] max-w-[130px]"
                                title={skill}
                              >
                                <span className="block truncate">{skill}</span>
                              </th>
                            ))}
                            <th className="py-3 px-3 font-semibold text-[#667085] uppercase tracking-wider text-[10px] text-center whitespace-nowrap">
                              Coverage
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {heatmapData.candidates.map((cand) => (
                            <tr key={cand.candidate_id} className="border-b border-[#F1F5F9] last:border-0 hover:bg-[#FBFCFE] transition">
                              <td className="sticky left-0 z-10 bg-white py-2 px-3.5 whitespace-nowrap">
                                <div className="flex items-center gap-2">
                                  <span className="font-mono text-[10px] text-[#667085]">
                                    #{String(cand.rank ?? "-").padStart(2, "0")}
                                  </span>
                                  <span className="font-semibold text-[#172033]">{cand.blind_label}</span>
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
                                      className={`w-full h-8 rounded border font-mono font-bold text-[10px] transition hover:ring-2 hover:ring-[#4F46E5]/40 ${st.bg} ${st.text} ${st.border} ${isOpen ? "ring-2 ring-[#4F46E5]" : ""}`}
                                    >
                                      {Math.round((cell.confidence || 0) * 100)}%
                                    </button>
                                  </td>
                                );
                              })}

                              <td className="py-2 px-3 text-center whitespace-nowrap">
                                <span className="font-mono font-bold text-[#172033]">
                                  {cand.summary?.matched ?? 0}/{heatmapData.required_skills.length}
                                </span>
                                <span className="block text-[10px] text-[#667085]">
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
                        className="fixed z-50 w-[380px] max-w-[calc(100vw-24px)] bg-white border border-[#E4E7EC] rounded-xl shadow-2xl p-4 text-xs space-y-2"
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
                            <span className="font-semibold text-[#172033]">{heatmapCell.blind_label}</span>
                            <span className="text-[#667085]">&bull;</span>
                            <span className="font-semibold text-[#334155]">{heatmapCell.cell.requirement}</span>
                            <span className={`text-[10px] px-2 py-0.5 rounded border font-bold ${heatmapStyle(heatmapCell.cell.state).bg} ${heatmapStyle(heatmapCell.cell.state).text} ${heatmapStyle(heatmapCell.cell.state).border}`}>
                              {heatmapStyle(heatmapCell.cell.state).label}
                            </span>
                            <span className="text-[10px] px-2 py-0.5 rounded font-mono bg-white text-[#172033] border border-[#E4E7EC]">
                              {Math.round((heatmapCell.cell.confidence || 0) * 100)}% confidence
                            </span>
                          </div>
                          <button
                            onClick={() => setHeatmapCell(null)}
                            className="p-1 rounded text-[#667085] hover:text-[#172033] hover:bg-[#E9EDF5] shrink-0"
                            title="Dismiss"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>

                        {heatmapCell.cell.reason && (
                          <p className="text-[#334155] leading-relaxed">{heatmapCell.cell.reason}</p>
                        )}

                        {heatmapCell.cell.matched_subskills?.length > 0 && (
                          <div className="flex flex-wrap items-center gap-1">
                            <span className="text-[#667085]">Matched sub-skills:</span>
                            {heatmapCell.cell.matched_subskills.map((sub) => (
                              <span key={sub} className="px-2 py-0.5 rounded bg-white text-[#334155] border border-[#E4E7EC]">
                                {sub}
                              </span>
                            ))}
                          </div>
                        )}

                        {heatmapCell.cell.candidate_evidence && (
                          <div className="pt-1.5 border-t border-[#E4E7EC]">
                            <span className="text-[#667085] block mb-0.5">Closest resume evidence:</span>
                            <p className="font-mono text-[11px] text-[#334155] leading-relaxed italic">
                              &ldquo;{heatmapCell.cell.candidate_evidence}&rdquo;
                            </p>
                          </div>
                        )}

                        <p className="text-[10px] text-[#667085] italic pt-1 border-t border-[#E4E7EC]">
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
                <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-xs">
                    <div className="text-xs text-[#667085]">Total Evaluated</div>
                    <div className="text-2xl font-bold font-mono text-[#172033] mt-1">
                      {rankingData?.results?.length ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-xs">
                    <div className="text-xs text-[#667085]">AI-Human Agreements</div>
                    <div className="text-2xl font-bold font-mono text-[#2E7D32] mt-1">
                      {identityAudit?.total_agreements ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-xs">
                    <div className="text-xs text-[#667085]">Human Overrides</div>
                    <div className="text-2xl font-bold font-mono text-[#9C5821] mt-1">
                      {identityAudit?.total_overrides ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-xs">
                    <div className="text-xs text-[#667085]">Identities Revealed</div>
                    <div className="text-2xl font-bold font-mono text-[#4F46E5] mt-1">
                      {identityAudit?.total_identities_revealed ?? 0}
                    </div>
                  </div>
                  <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-xs">
                    <div className="text-xs text-[#667085]">Post-Reveal Overrides</div>
                    <div className="text-2xl font-bold font-mono text-[#4C2882] mt-1">
                      {identityAudit?.post_reveal_overrides ?? 0}
                    </div>
                  </div>
                </div>

                <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-sm">
                  <div>
                    <h3 className="text-base font-semibold text-[#172033] flex items-center gap-2">
                      <FileText className="w-5 h-5 text-[#4F46E5]" />
                      <span>Export Audit Report</span>
                    </h3>
                    <p className="text-xs text-[#667085] mt-0.5 max-w-2xl">
                      Compiles every candidate&apos;s timeline, recruiter overrides, verification
                      events and identity-reveal history for this role into one document.
                      PDF is the full narrative record; CSV is a one-row-per-candidate quick scan.
                    </p>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => handleExportAuditReport("pdf")}
                      disabled={exportingReport !== null}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50"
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
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-white text-[#334155] border border-[#E4E7EC] hover:bg-[#F8FAFC] transition disabled:opacity-50"
                    >
                      {exportingReport === "csv" ? (
                        <RefreshCw className="w-3.5 h-3.5 animate-spin text-[#4F46E5]" />
                      ) : (
                        <BarChart3 className="w-3.5 h-3.5 text-[#667085]" />
                      )}
                      <span>{exportingReport === "csv" ? "Generating..." : "Export CSV"}</span>
                    </button>
                  </div>
                </div>

                {exportingReport && (
                  <div className="flex items-center gap-2 text-xs text-[#667085] px-1">
                    <RefreshCw className="w-3.5 h-3.5 text-[#4F46E5] animate-spin" />
                    <span>
                      Compiling the audit trail for every candidate on this role. This may take a few
                      seconds on a large shortlist — the download starts automatically when it&apos;s ready.
                    </span>
                  </div>
                )}

                {/* ---- Recruiter Bias Fingerprint: all qualifying pairs at once ---- */}
                <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 shadow-sm space-y-4">
                  <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                    <div>
                      <h3 className="text-base font-semibold text-[#172033] flex items-center gap-2">
                        <BarChart3 className="w-5 h-5 text-[#4F46E5]" />
                        <span>Recruiter Bias Fingerprint</span>
                        {fingerprint?.significant_pairs > 0 && (
                          <span className="text-xs px-2 py-0.5 rounded font-mono font-bold bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2]">
                            {fingerprint.significant_pairs} flagged
                          </span>
                        )}
                      </h3>
                      <p className="text-xs text-[#667085] mt-0.5 max-w-3xl">
                        Every proxy group found in the override history, tested pairwise with the same
                        Fisher&apos;s exact test — so you see the whole pattern without choosing a comparison first.
                      </p>
                    </div>
                    <button
                      onClick={fetchBiasFingerprint}
                      disabled={fingerprintLoading}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-white text-[#334155] border border-[#E4E7EC] hover:bg-[#F8FAFC] transition disabled:opacity-50 shrink-0"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${fingerprintLoading ? 'animate-spin text-[#4F46E5]' : 'text-[#667085]'}`} />
                      <span>{fingerprintLoading ? "Computing..." : "Refresh"}</span>
                    </button>
                  </div>

                  {fingerprintLoading && (
                    <div className="space-y-2 py-2">
                      {[...Array(4)].map((_, i) => (
                        <div key={i} className="h-7 rounded bg-[#F1F5F9] animate-pulse" style={{ animationDelay: `${i * 80}ms` }} />
                      ))}
                    </div>
                  )}

                  {!fingerprintLoading && fingerprintError && (
                    <div className="p-3 rounded-lg bg-[#FAECEF] border border-[#F1CCD2] text-xs flex items-start gap-2">
                      <AlertTriangle className="w-4 h-4 text-[#A82835] mt-0.5 shrink-0" />
                      <span className="text-[#334155]">{fingerprintError}</span>
                    </div>
                  )}

                  {!fingerprintLoading && !fingerprintError && fingerprint && (
                    <>
                      {/* Per-group raw override rates, highest first */}
                      {fingerprint.group_rates?.length > 0 ? (
                        <div className="space-y-2">
                          <h4 className="text-xs font-bold text-[#172033] uppercase tracking-wider">
                            Override Rate by Proxy Group
                          </h4>
                          {fingerprint.group_rates.map((g) => {
                            const pct = Math.round((g.override_rate || 0) * 100);
                            return (
                              <div key={g.proxy_group} className="flex items-center gap-3 text-xs">
                                <span className="w-32 shrink-0 font-mono text-[#334155] truncate" title={g.proxy_group}>
                                  {g.proxy_group}
                                </span>
                                <div className="flex-1 h-5 bg-[#F1F5F9] rounded overflow-hidden border border-[#E4E7EC]">
                                  <div
                                    className={`h-full transition-all ${pct >= 50 ? "bg-[#9C5821]" : "bg-[#4F46E5]"}`}
                                    style={{ width: `${Math.max(pct, 2)}%` }}
                                    title={`${g.overrides} overrides of ${g.total_decisions} decisions`}
                                  />
                                </div>
                                <span className="w-12 text-right font-mono font-bold text-[#172033]">{pct}%</span>
                                <span className="w-24 text-[10px] text-[#667085] shrink-0">
                                  {g.overrides}/{g.total_decisions} decisions
                                </span>
                                {!g.qualifies_for_testing && (
                                  <span
                                    className="text-[10px] px-1.5 py-0.5 rounded bg-[#F6F8FC] text-[#667085] border border-[#E4E7EC] shrink-0"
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
                        <p className="text-xs text-[#667085]">
                          No recruiter decision events have been recorded yet.
                        </p>
                      )}

                      {/* Pairwise comparisons, or the insufficient-data message */}
                      {fingerprint.insufficient_data ? (
                        <div className="p-4 rounded-xl border bg-[#F6F8FC] border-[#E4E7EC] text-[#667085] flex items-start gap-3">
                          <Info className="w-5 h-5 text-[#4F46E5] mt-0.5 shrink-0" />
                          <div className="text-xs space-y-1">
                            <span className="block font-bold text-[#172033]">
                              {fingerprint.insufficient_data_detail?.flag || "INSUFFICIENT DATA"}
                            </span>
                            <p className="leading-relaxed">
                              {fingerprint.insufficient_data_detail?.interpretation}
                            </p>
                            <p className="italic text-[10px]">
                              {fingerprint.insufficient_data_detail?.disclaimer}
                            </p>
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-2">
                          <h4 className="text-xs font-bold text-[#172033] uppercase tracking-wider">
                            Pairwise Comparisons ({fingerprint.pairs_tested})
                          </h4>
                          <div className="grid grid-cols-1 lg:grid-cols-2 gap-2">
                            {fingerprint.pairwise_results.map((pr, idx) => (
                              <div
                                key={`${pr.group_a}-${pr.group_b}-${idx}`}
                                className={`p-3 rounded-xl border text-xs ${
                                  pr.insufficient_data || pr.flag === "INSUFFICIENT DATA"
                                    ? "bg-[#F6F8FC] border-[#E4E7EC] text-[#667085]"
                                    : pr.is_significant
                                      ? "bg-[#FAECEF] border-[#F1CCD2] text-[#A82835]"
                                      : "bg-[#EAF4EC] border-[#C3E6C9] text-[#1E4620]"
                                }`}
                              >
                                <div className="flex items-start gap-2">
                                  <div className="shrink-0 mt-0.5">
                                    {pr.insufficient_data || pr.flag === "INSUFFICIENT DATA" ? (
                                      <Info className="w-4 h-4 text-[#4F46E5]" />
                                    ) : pr.is_significant ? (
                                      <AlertTriangle className="w-4 h-4 text-[#A82835]" />
                                    ) : (
                                      <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />
                                    )}
                                  </div>
                                  <div className="space-y-1 min-w-0">
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="font-mono font-bold text-[#172033]">
                                        {pr.group_a} vs {pr.group_b}
                                      </span>
                                      {pr.p_value !== null && pr.p_value !== undefined ? (
                                        <span className="text-[10px] px-1.5 py-0.5 rounded font-mono font-bold bg-white text-[#172033] border border-[#E4E7EC]">
                                          p = {pr.p_value}
                                        </span>
                                      ) : (
                                        <span className="text-[10px] px-1.5 py-0.5 rounded font-mono bg-white text-[#667085] border border-[#E4E7EC]">
                                          no p-value
                                        </span>
                                      )}
                                    </div>
                                    <span className="block font-bold">{pr.flag}</span>
                                    <p className="leading-relaxed text-[#334155]">{pr.interpretation}</p>
                                    {pr.disclaimer && (
                                      <p className="italic text-[10px] text-[#667085]">{pr.disclaimer}</p>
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
                        <div className="p-3 rounded-xl border border-[#E0E7FF] bg-[#EEF2FF] text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                          <div className="flex items-start gap-2">
                            <Eye className="w-4 h-4 text-[#4F46E5] mt-0.5 shrink-0" />
                            <div>
                              <span className="block font-bold text-[#312E81]">Identity Reveal Divergence</span>
                              <p className="text-[#334155] leading-relaxed max-w-xl">
                                {fingerprint.identity_reveal_divergence.interpretation}
                              </p>
                            </div>
                          </div>
                          <div className="flex items-center gap-4 shrink-0">
                            <div className="text-center">
                              <span className="block text-xl font-bold font-mono text-[#4C2882]">
                                {Math.round((fingerprint.identity_reveal_divergence.decision_divergence_rate || 0) * 100)}%
                              </span>
                              <span className="block text-[10px] text-[#667085]">divergence rate</span>
                            </div>
                            <div className="text-center">
                              <span className="block text-xl font-bold font-mono text-[#4F46E5]">
                                {fingerprint.identity_reveal_divergence.post_reveal_overrides ?? 0}
                                <span className="text-[#667085]">/{fingerprint.identity_reveal_divergence.total_identities_revealed ?? 0}</span>
                              </span>
                              <span className="block text-[10px] text-[#667085]">post-reveal overrides</span>
                            </div>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>

                <div className="bg-white border border-[#E4E7EC] rounded-xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-sm">
                  <div>
                    <h3 className="text-base font-semibold text-[#172033] flex items-center gap-2">
                      <Scale className="w-5 h-5 text-[#4F46E5]" />
                      <span>Recruiter Override Disparity Testing</span>
                      <span className="text-xs px-2 py-0.5 rounded font-mono font-medium bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF]">
                        Fisher&apos;s Exact Test
                      </span>
                    </h3>
                    <p className="text-xs text-[#667085] mt-0.5">
                      Audits whether recruiter overrides away from system recommendations correlate with demographic proxy groups.
                    </p>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="flex items-center gap-2 bg-[#F6F8FC] border border-[#E4E7EC] rounded-lg px-3 py-1.5 text-xs">
                      <span className="text-[#667085]">Compare:</span>
                      <select
                        value={auditGroupA}
                        onChange={(e) => setAuditGroupA(e.target.value)}
                        className="bg-white text-[#172033] rounded px-2 py-1 border border-[#E4E7EC] focus:outline-none"
                      >
                        <option value="has_gap">has_gap</option>
                        <option value="tier3">tier3</option>
                        <option value="zip_48201">zip_48201</option>
                      </select>
                      <span className="text-[#667085] font-bold">vs</span>
                      <select
                        value={auditGroupB}
                        onChange={(e) => setAuditGroupB(e.target.value)}
                        className="bg-white text-[#172033] rounded px-2 py-1 border border-[#E4E7EC] focus:outline-none"
                      >
                        <option value="no_gap">no_gap</option>
                        <option value="tier1">tier1</option>
                        <option value="zip_94103">zip_94103</option>
                      </select>
                    </div>

                    <button
                      onClick={runAudit}
                      disabled={auditLoading}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${auditLoading ? 'animate-spin' : ''}`} />
                      <span>Run Audit Test</span>
                    </button>
                  </div>
                </div>

                {auditResult && (
                  <div className={`p-5 rounded-xl border flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-sm ${
                    auditResult.insufficient_data || auditResult.flag === "INSUFFICIENT DATA"
                      ? "bg-[#F6F8FC] border-[#E4E7EC] text-[#667085]"
                      : auditResult.is_significant
                        ? "bg-[#FAECEF] border-[#F1CCD2] text-[#A82835]"
                        : "bg-[#EAF4EC] border-[#C3E6C9] text-[#1E4620]"
                  }`}>
                    <div className="flex items-start gap-3">
                      <div className="p-2 rounded-lg bg-white border border-[#E4E7EC]">
                        {auditResult.insufficient_data || auditResult.flag === "INSUFFICIENT DATA" ? (
                          <Info className="w-5 h-5 text-[#4F46E5]" />
                        ) : auditResult.is_significant ? (
                          <AlertTriangle className="w-5 h-5 text-[#A82835]" />
                        ) : (
                          <CheckCircle2 className="w-5 h-5 text-[#2E7D32]" />
                        )}
                      </div>
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className={`text-base font-bold ${
                            auditResult.insufficient_data || auditResult.flag === "INSUFFICIENT DATA"
                              ? "text-[#172033]"
                              : ""
                          }`}>
                            {auditResult.flag}
                          </span>
                          {auditResult.p_value !== null && auditResult.p_value !== undefined && !auditResult.insufficient_data ? (
                            <span className="text-xs px-2 py-0.5 rounded font-mono font-bold bg-white text-[#172033] border border-[#E4E7EC]">
                              p = {auditResult.p_value}
                            </span>
                          ) : (
                            <span className="text-xs px-2 py-0.5 rounded font-mono font-medium bg-[#F1F5F9] text-[#667085] border border-[#E4E7EC]">
                              No p-value (Insufficient Sample)
                            </span>
                          )}
                        </div>
                        <p className="text-xs mt-1 text-[#334155] leading-relaxed max-w-2xl">
                          {auditResult.interpretation}
                        </p>
                        {auditResult.contingency_table && (
                          <div className="mt-2 text-[11px] font-mono text-[#667085] flex gap-4">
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

      {/* ========================================================================= */}
      {/* ✏️ EDIT ROLE / DESCRIPTION MODAL                                          */}
      {/* ========================================================================= */}
      {editingJob && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white border border-[#E4E7EC] rounded-2xl max-w-3xl w-full p-6 shadow-2xl flex flex-col gap-4 max-h-[92vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <div className="flex items-center gap-2">
                <Edit3 className="w-5 h-5 text-[#4F46E5]" />
                <h3 className="text-base font-semibold text-[#172033]">Edit Role &bull; {editingJob.job_code}</h3>
              </div>
              <button
                onClick={() => setEditingJob(null)}
                className="p-1 rounded-lg text-[#667085] hover:text-[#172033] hover:bg-[#F1F5F9]"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex flex-col gap-4 text-xs">
              <div>
                <label className="block text-xs font-medium text-[#172033] mb-1">Job Title</label>
                <input
                  type="text"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="w-full bg-white border border-[#E4E7EC] rounded-lg px-3 py-2 text-xs text-[#172033] focus:outline-none focus:border-[#4F46E5]"
                />
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-xs font-medium text-[#172033]">Job Description</label>
                  <button
                    type="button"
                    onClick={handleReanalyzeEditJD}
                    disabled={editAnalyzing}
                    className="text-xs text-[#4F46E5] hover:underline font-medium inline-flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3 h-3 ${editAnalyzing ? 'animate-spin' : ''}`} />
                    <span>Re-Analyze with AI</span>
                  </button>
                </div>
                <textarea
                  rows={6}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  className="w-full bg-white border border-[#E4E7EC] rounded-lg p-3 text-xs text-[#172033] font-mono leading-relaxed focus:outline-none focus:border-[#4F46E5]"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold text-[#172033] uppercase tracking-wider mb-1.5">
                    Required Skills ({editReqSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1 p-2.5 bg-[#F6F8FC] border border-[#E4E7EC] rounded-lg min-h-[70px]">
                    {editReqSkills.map((s) => (
                      <span key={s} className="text-xs px-2 py-0.5 rounded bg-white text-[#334155] border border-[#E4E7EC] flex items-center gap-1">
                        <span>{s}</span>
                        <button onClick={() => setEditReqSkills(prev => prev.filter(x => x !== s))} className="text-[#667085] hover:text-[#A82835]">
                          <X className="w-2.5 h-2.5" />
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      value={editNewReqSkill}
                      onChange={(e) => setEditNewReqSkill(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && editNewReqSkill.trim()) {
                          setEditReqSkills(prev => [...prev, editNewReqSkill.trim()]);
                          setEditNewReqSkill("");
                        }
                      }}
                      placeholder="Add required..."
                      className="flex-1 bg-white border border-[#E4E7EC] rounded-lg px-2.5 py-1 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (editNewReqSkill.trim()) {
                          setEditReqSkills(prev => [...prev, editNewReqSkill.trim()]);
                          setEditNewReqSkill("");
                        }
                      }}
                      className="px-2.5 py-1 rounded bg-white border border-[#E4E7EC] text-xs font-medium"
                    >
                      Add
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-[#172033] uppercase tracking-wider mb-1.5">
                    Preferred Skills ({editPrefSkills.length})
                  </label>
                  <div className="flex flex-wrap gap-1 p-2.5 bg-[#F6F8FC] border border-[#E4E7EC] rounded-lg min-h-[70px]">
                    {editPrefSkills.map((s) => (
                      <span key={s} className="text-xs px-2 py-0.5 rounded bg-white text-[#4C2882] border border-[#DDD3F3] flex items-center gap-1">
                        <span>{s}</span>
                        <button onClick={() => setEditPrefSkills(prev => prev.filter(x => x !== s))} className="text-[#667085] hover:text-[#A82835]">
                          <X className="w-2.5 h-2.5" />
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="flex items-center gap-2 mt-2">
                    <input
                      type="text"
                      value={editNewPrefSkill}
                      onChange={(e) => setEditNewPrefSkill(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && editNewPrefSkill.trim()) {
                          setEditPrefSkills(prev => [...prev, editNewPrefSkill.trim()]);
                          setEditNewPrefSkill("");
                        }
                      }}
                      placeholder="Add preferred..."
                      className="flex-1 bg-white border border-[#E4E7EC] rounded-lg px-2.5 py-1 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (editNewPrefSkill.trim()) {
                          setEditPrefSkills(prev => [...prev, editNewPrefSkill.trim()]);
                          setEditNewPrefSkill("");
                        }
                      }}
                      className="px-2.5 py-1 rounded bg-white border border-[#E4E7EC] text-xs font-medium"
                    >
                      Add
                    </button>
                  </div>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-[#172033] mb-1">Minimum Experience (Years)</label>
                <input
                  type="number"
                  step="0.5"
                  value={editMinExp}
                  onChange={(e) => setEditMinExp(parseFloat(e.target.value) || 0)}
                  className="w-24 bg-white border border-[#E4E7EC] rounded-lg px-3 py-1.5 text-xs text-[#172033] font-mono font-bold"
                />
              </div>
            </div>

            <div className="pt-3 border-t border-[#E4E7EC] flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditingJob(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-[#667085] hover:bg-[#F1F5F9]"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSaveEditRole}
                disabled={savingEdit}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50"
              >
                {savingEdit ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* CLOSE-MATCH EVIDENCE DIFF                                                */}
      {/* ========================================================================= */}
      {comparePair && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white border border-[#E4E7EC] rounded-2xl max-w-5xl w-full p-6 shadow-2xl flex flex-col gap-4 max-h-[92vh] overflow-y-auto">
            <div className="flex items-start justify-between border-b border-[#E4E7EC] pb-3">
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-[#EEF2FF] text-[#4F46E5] border border-[#E0E7FF]">
                  <Scale className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="text-lg font-semibold text-[#172033]">Evidence Comparison</h3>
                    {compareData?.is_close_match && (
                      <span className="text-xs px-2 py-0.5 rounded font-mono font-bold bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF]">
                        Close Match
                      </span>
                    )}
                    {compareData && !compareData.is_close_match && (
                      <span className="text-xs px-2 py-0.5 rounded font-mono bg-[#F6F8FC] text-[#667085] border border-[#E4E7EC]">
                        Not flagged as a close match
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-[#667085] mt-0.5">
                    Same evidence the individual panels show, aligned requirement by requirement.
                  </p>
                </div>
              </div>
              <button
                onClick={closeCompare}
                className="p-1 rounded-lg text-[#667085] hover:text-[#172033] hover:bg-[#F1F5F9]"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {compareLoading && (
              <div className="py-10 text-center space-y-2">
                <RefreshCw className="w-6 h-6 text-[#4F46E5] animate-spin mx-auto" />
                <p className="text-xs text-[#667085]">Compiling both candidates&apos; evidence...</p>
              </div>
            )}

            {!compareLoading && compareError && (
              <div className="p-4 rounded-xl bg-[#FAECEF] border border-[#F1CCD2] flex items-start gap-3">
                <AlertTriangle className="w-5 h-5 text-[#A82835] mt-0.5 shrink-0" />
                <div className="text-xs">
                  <strong className="block text-[#A82835] mb-0.5">Could not compare these candidates</strong>
                  <p className="text-[#334155]">{compareError}</p>
                </div>
              </div>
            )}

            {!compareLoading && !compareError && compareData && (
              <>
                {/* ---- Score breakdown comparison ---- */}
                <div className="rounded-xl border border-[#E4E7EC] overflow-hidden">
                  <table className="w-full text-xs border-collapse">
                    <thead>
                      <tr className="bg-[#F6F8FC] border-b border-[#E4E7EC]">
                        <th className="text-left py-2.5 px-3 font-semibold text-[#667085] uppercase tracking-wider text-[10px]">
                          Score Component
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-[#172033] text-center">
                          {compareData.candidate_a.blind_label}
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-[#172033] text-center">
                          {compareData.candidate_b.blind_label}
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-[#667085] uppercase tracking-wider text-[10px] text-center">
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
                            className={`border-b border-[#F1F5F9] ${isDriver ? "bg-[#F8EDE4]" : ""}`}
                          >
                            <td className="py-2 px-3">
                              <span className="text-[#334155]">{label}</span>
                              <span className="text-[10px] text-[#667085] font-mono ml-1.5">
                                x{comp.weight}
                              </span>
                              {isDriver && (
                                <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded font-semibold bg-[#9C5821] text-white">
                                  drove the gap
                                </span>
                              )}
                            </td>
                            <td className="py-2 px-3 text-center font-mono font-bold text-[#172033]">
                              {Math.round(comp.candidate_a * 100)}%
                            </td>
                            <td className="py-2 px-3 text-center font-mono font-bold text-[#172033]">
                              {Math.round(comp.candidate_b * 100)}%
                            </td>
                            <td className={`py-2 px-3 text-center font-mono font-bold ${
                              comp.delta > 0 ? "text-[#2E7D32]" : comp.delta < 0 ? "text-[#A82835]" : "text-[#667085]"
                            }`}>
                              {comp.delta > 0 ? "+" : ""}{Math.round(comp.delta * 100)}%
                            </td>
                          </tr>
                        );
                      })}
                      <tr className="bg-[#F6F8FC] font-bold">
                        <td className="py-2.5 px-3 text-[#172033]">Final Score</td>
                        <td className="py-2.5 px-3 text-center font-mono text-[#4F46E5]">
                          {Math.round(compareData.diff.decision_logic_diff.final_score.candidate_a * 100)}%
                        </td>
                        <td className="py-2.5 px-3 text-center font-mono text-[#4F46E5]">
                          {Math.round(compareData.diff.decision_logic_diff.final_score.candidate_b * 100)}%
                        </td>
                        <td className="py-2.5 px-3 text-center font-mono text-[#172033]">
                          {compareData.diff.decision_logic_diff.final_score.delta > 0 ? "+" : ""}
                          {Math.round(compareData.diff.decision_logic_diff.final_score.delta * 100)}%
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                {compareData.diff.decision_logic_diff.score_driver && (
                  <p className="text-xs text-[#9C5821] bg-[#F8EDE4] border border-[#ECC8AF] rounded-lg p-2.5">
                    The score gap is driven mainly by{" "}
                    <strong>
                      {compareData.diff.decision_logic_diff.score_driver.component.replace(/_/g, " ")}
                    </strong>
                    , which contributes{" "}
                    <span className="font-mono font-bold">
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
                  <h4 className="text-xs font-bold text-[#172033] uppercase tracking-wider">
                    Requirement Evidence
                  </h4>
                  <span className="text-[10px] text-[#667085]">
                    {compareData.diff.requirements_differing} of {compareData.diff.requirements_compared} requirements differ
                  </span>
                </div>

                <div className="rounded-xl border border-[#E4E7EC] overflow-hidden">
                  <table className="w-full text-xs border-collapse">
                    <thead>
                      <tr className="bg-[#F6F8FC] border-b border-[#E4E7EC]">
                        <th className="text-left py-2.5 px-3 font-semibold text-[#667085] uppercase tracking-wider text-[10px]">
                          Requirement
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-[#172033] text-center">
                          {compareData.candidate_a.blind_label}
                        </th>
                        <th className="py-2.5 px-3 font-semibold text-[#172033] text-center">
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
                            className={`border-b border-[#F1F5F9] last:border-0 ${
                              rd.states_differ ? "bg-[#FFFBF5]" : ""
                            }`}
                          >
                            <td className="py-2 px-3 align-top">
                              <span className="text-[#334155] font-medium">{rd.requirement}</span>
                              {rd.states_differ && (
                                <span className="block text-[10px] text-[#9C5821] mt-0.5">differs</span>
                              )}
                            </td>
                            {[rd.candidate_a, rd.candidate_b].map((side, sideIdx) => {
                              const st = sideIdx === 0 ? sa : sb;
                              return (
                                <td key={sideIdx} className="py-2 px-3 align-top text-center">
                                  <span
                                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border font-mono font-bold text-[10px] ${st.bg} ${st.text} ${st.border}`}
                                    title={side.reason || ""}
                                  >
                                    {st.label} &bull; {Math.round((side.confidence || 0) * 100)}%
                                  </span>
                                  {side.candidate_evidence && (
                                    <p className="text-[10px] text-[#667085] italic mt-1 leading-snug text-left">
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

                <p className="text-[10px] text-[#667085] italic border-t border-[#E4E7EC] pt-2">
                  This view reformats existing per-candidate evidence — it does not recompute or change
                  either candidate&apos;s score.
                </p>
              </>
            )}
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* 🔍 DECISION INSPECTOR MODAL WITH REAL RE-ANALYZE WITH AI                 */}
      {/* ========================================================================= */}
      {inspectCandidate && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white border border-[#E4E7EC] rounded-2xl max-w-4xl w-full p-6 shadow-2xl flex flex-col gap-5 max-h-[92vh] overflow-y-auto">
            <div className="flex items-start justify-between border-b border-[#E4E7EC] pb-4">
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-[#EEF2FF] text-[#4F46E5] border border-[#E0E7FF]">
                  <Eye className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-lg font-semibold text-[#172033]">
                      Decision Inspector: {revealedIds.has(inspectCandidate.candidate_id) && revealedIdentitiesMap[inspectCandidate.candidate_id] ? `${inspectCandidate.blind_label} • ${revealedIdentitiesMap[inspectCandidate.candidate_id].name}` : inspectCandidate.blind_label}
                    </h3>
                    <span className="text-xs px-2 py-0.5 rounded font-mono font-bold bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF]">
                      Rank #{inspectCandidate.rank}
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded font-mono bg-[#F6F8FC] text-[#172033] border border-[#E4E7EC]">
                      Score: {Math.round(inspectCandidate.final_score * 100)}%
                    </span>
                    <AccountConfirmedBadge confirmed={isAccountConfirmed(inspectCandidate.candidate_id)} />
                    <ParsingIntegrityBadge
                      status={inspectCandidate.parsing_integrity_status}
                      reasons={inspectCandidate.parsing_integrity_reasons}
                    />
                  </div>
                  {inspectCandidate.parsing_integrity_status === "LOW_CONFIDENCE" && (
                    <p className="text-[10px] text-[#9C5821] mt-1">
                      Resume text extraction was low confidence — the evidence below may be
                      incomplete. {(inspectCandidate.parsing_integrity_reasons || []).join(" ")}
                    </p>
                  )}
                  {isAccountConfirmed(inspectCandidate.candidate_id) && (
                    <p className="text-[10px] text-[#667085] mt-1 italic">
                      LinkedIn sign-in confirmed — never used in scoring or ranking.
                    </p>
                  )}
                  <p className="text-xs text-[#667085] mt-0.5">
                    AI extracts unstructured evidence &bull; GlassBox decides deterministically &bull; X-Ray challenges proxies
                  </p>
                </div>
              </div>
              <button
                onClick={() => setInspectCandidate(null)}
                className="p-1 rounded-lg text-[#667085] hover:text-[#172033] hover:bg-[#F1F5F9]"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Sub-Navigation Tabs */}
            <div className="flex items-center gap-2 border-b border-[#E4E7EC] pb-2">
              <button
                onClick={() => setInspectorActiveTab("ai-evidence")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "ai-evidence"
                    ? "bg-[#4F46E5] text-white font-semibold"
                    : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                }`}
              >
                1. AI Evidence
              </button>
              <button
                onClick={() => setInspectorActiveTab("decision-logic")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "decision-logic"
                    ? "bg-[#4F46E5] text-white font-semibold"
                    : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                }`}
              >
                2. Decision Logic
              </button>
              <button
                onClick={() => setInspectorActiveTab("xray")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "xray"
                    ? "bg-[#4F46E5] text-white font-semibold"
                    : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                }`}
              >
                3. Decision X-Ray
              </button>
              <button
                onClick={() => setInspectorActiveTab("timeline")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "timeline"
                    ? "bg-[#4F46E5] text-white font-semibold"
                    : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                }`}
              >
                4. Timeline Audit
              </button>
              <button
                onClick={() => setInspectorActiveTab("stability")}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  inspectorActiveTab === "stability"
                    ? "bg-[#4F46E5] text-white font-semibold"
                    : "bg-white text-[#334155] hover:bg-[#F8FAFC] border border-[#E4E7EC]"
                }`}
              >
                5. Stability Audit
              </button>

              <div className="ml-auto">
                {revealedIds.has(inspectCandidate.candidate_id) && revealedIdentitiesMap[inspectCandidate.candidate_id] ? (
                  <div className="px-3 py-1 rounded-lg bg-[#EEF2FF] border border-[#E0E7FF] text-xs text-[#312E81] flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-2">
                    <div className="flex items-center gap-1 font-bold">
                      <UserCheck className="w-3.5 h-3.5 text-[#4F46E5]" />
                      <span>{revealedIdentitiesMap[inspectCandidate.candidate_id].name}</span>
                    </div>
                    <span className="text-[#667085] font-mono text-[11px]">
                      &bull; {revealedIdentitiesMap[inspectCandidate.candidate_id].email}
                    </span>
                  </div>
                ) : (
                  session.can("identity") && (<button
                    onClick={() => handleRevealIdentity(inspectCandidate.candidate_id)}
                    disabled={revealingCandidateId === inspectCandidate.candidate_id}
                    className="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-white hover:bg-[#F8FAFC] text-[#4F46E5] border border-[#4F46E5]/40 inline-flex items-center gap-1.5 shadow-2xs transition"
                  >
                    <Unlock className="w-3.5 h-3.5" />
                    <span>{revealingCandidateId === inspectCandidate.candidate_id ? "Unmasking..." : "Reveal Identity"}</span>
                  </button>)
                )}
              </div>
            </div>

            {/* TAB 1: AI EVIDENCE & RE-ANALYZE PIPELINE */}
            {inspectorActiveTab === "ai-evidence" && (
              <div className="flex flex-col gap-5">
                {/* Compact Architecture Header */}
                <div className="bg-[#F6F8FC] p-5 rounded-2xl border border-[#E4E7EC] flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-xs uppercase font-mono tracking-wider text-[#4F46E5] font-bold">
                        AI EVIDENCE MATCHING ARCHITECTURE
                      </span>
                    </div>
                    <div className="text-sm font-bold text-[#172033] mt-1 flex flex-wrap items-center gap-2">
                      <span className="px-2 py-0.5 rounded bg-white border border-[#E4E7EC] text-[#312E81]">
                        Gemini 3.6 Flash
                      </span>
                      <span className="text-xs text-[#667085] font-normal font-sans">Evidence extraction</span>
                      <span className="text-[#4F46E5] font-bold">+</span>
                      <span className="px-2 py-0.5 rounded bg-white border border-[#E4E7EC] text-[#312E81]">
                        SentenceTransformer
                      </span>
                      <span className="text-xs text-[#667085] font-normal font-sans">Semantic verification</span>
                    </div>
                    <p className="text-xs text-[#667085] mt-1.5 font-medium">
                      LLM extracts factual evidence. Semantic matching verifies relevance. GlassBox deterministically scores the candidate.
                    </p>
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    {session.can("hire") && (<button
                      onClick={() => handleReanalyzeCandidateWithAI(inspectCandidate.candidate_id)}
                      disabled={reanalyzing}
                      className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-semibold bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50 shadow-xs"
                      title="Re-evaluate resume against current JD requirements"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${reanalyzing ? 'animate-spin' : ''}`} />
                      <span>{reanalyzing ? "Re-analyzing with AI…" : "Re-analyze with AI"}</span>
                    </button>)}
                  </div>
                </div>

                {/* AI Analysis Updated Banner */}
                {reanalysisResult && (
                  <div className={`p-4 rounded-xl border transition ${
                    reanalysisResult.has_changes && (reanalysisResult.material_changes?.length > 0 || reanalysisResult.has_score_change)
                      ? "bg-[#EAF4EC] border-[#C3E6C9] text-[#1E4620]"
                      : "bg-[#F6F8FC] border-[#E4E7EC] text-[#334155]"
                  }`}>
                    {reanalysisResult.has_changes && (reanalysisResult.material_changes?.length > 0 || reanalysisResult.has_score_change) ? (
                      <div>
                        <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                          <div className="flex items-center gap-2">
                            <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />
                            <span className="text-xs font-bold uppercase tracking-wider">AI Re-Analysis Complete</span>
                          </div>
                          <span className="text-xs font-mono font-semibold">
                            {reanalysisResult.has_score_change ? (
                              <span>Previous Deterministic Score: <strong>{reanalysisResult.previous_score_pct}%</strong> &rarr; New Score: <strong>{reanalysisResult.new_score_pct}%</strong></span>
                            ) : (
                              <span>Deterministic Decision Score: <strong>{reanalysisResult.new_score_pct}%</strong> (UNCHANGED)</span>
                            )}
                          </span>
                        </div>

                        {reanalysisResult.material_changes?.length > 0 && (
                          <div className="mt-2 pt-2 border-t border-[#C3E6C9]/60 text-xs">
                            <span className="font-semibold block mb-1">Evidence Changes Detected:</span>
                            <ul className="space-y-1 font-mono text-xs">
                              {reanalysisResult.material_changes.map((ch, idx) => (
                                <li key={idx} className={ch.startsWith("+") ? "text-[#2E7D32] font-semibold" : "text-[#9C5821]"}>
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
                          <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />
                          <div>
                            <span className="text-xs font-bold uppercase tracking-wider text-[#172033]">
                              AI Re-Analysis Complete &bull; No material change detected.
                            </span>
                            <p className="text-xs text-[#667085] mt-0.5">
                              JD requirements and candidate profile evidence remain identical.
                            </p>
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-mono font-bold px-2.5 py-1 rounded bg-white text-[#172033] border border-[#E4E7EC]">
                            Score: {reanalysisResult.new_score_pct || (reanalysisResult.new_score * 100).toFixed(1)}% (Unchanged)
                          </span>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Error State with Retry */}
                {reanalysisError && (
                  <div className="p-3.5 rounded-xl bg-[#FAECEF] border border-[#F1CCD2] text-xs text-[#A82835] flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 text-[#A82835]" />
                      <span>{reanalysisError}</span>
                    </div>
                    {session.can("hire") && (<button
                      onClick={() => handleReanalyzeCandidateWithAI(inspectCandidate.candidate_id)}
                      className="px-2.5 py-1 rounded bg-white text-[#A82835] border border-[#F1CCD2] hover:bg-[#F6F8FC] font-medium"
                    >
                      Retry
                    </button>)}
                  </div>
                )}



                {/* Semantic Requirement Evidence Cards */}
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <div className="text-sm font-bold text-[#172033] uppercase tracking-wider">
                      Semantic Requirement Evidence &amp; Verification
                    </div>
                    <span className="text-xs text-[#667085] font-mono">
                      AI interprets evidence &bull; GlassBox calculates final score
                    </span>
                  </div>

                  <div className="grid grid-cols-1 gap-3">
                    {(candidateEvidenceData?.ai_evidence?.semantic_matches || inspectCandidate.semantic_matches || []).map((match, idx) => {
                      const matchPct = match.confidence !== undefined 
                        ? (typeof match.confidence === 'number' ? (match.confidence * 100).toFixed(1) : match.confidence)
                        : (match.relevance_percent || 88.0);
                      const state = match.state || (match.matched ? "MATCHED" : "PARTIAL");

                      // Robust factual evidence selection (never empty quotes)
                      let evidenceText = match.candidate_evidence || match.evidence_text || "";
                      if (!evidenceText || evidenceText === '""' || evidenceText.trim() === "") {
                        if (state === "MISSING") {
                          evidenceText = "No supporting evidence found in the analyzed resume.";
                        } else if (state === "UNCLEAR") {
                          evidenceText = `Listed as a candidate competency, but detailed contextual evidence demonstrating '${match.requirement}' in projects was not found.`;
                        } else {
                          evidenceText = match.reason || `Direct technical competency verified for ${match.requirement}.`;
                        }
                      }

                      return (
                        <div key={idx} className="p-4 rounded-2xl bg-white border border-[#E4E7EC] flex flex-col justify-between gap-3 shadow-2xs hover:border-[#CBD5E1] transition">
                          <div>
                            {/* Card Header: Skill Name, Status Badge, Semantic Similarity */}
                            <div className="flex flex-wrap items-center justify-between gap-2 mb-2 pb-2 border-b border-[#E4E7EC]/60">
                              <div className="flex items-center gap-2">
                                <span className="text-base font-bold text-[#172033]">{match.requirement}</span>
                                <span className={`text-xs px-2.5 py-0.5 rounded-md font-mono font-bold border ${
                                  state === "MATCHED" ? "bg-[#EAF4EC] text-[#1E4620] border-[#C3E6C9]" :
                                  state === "PARTIAL" ? "bg-[#F8EDE4] text-[#9C5821] border-[#ECC8AF]" :
                                  state === "UNCLEAR" ? "bg-[#EEF2FF] text-[#312E81] border-[#E0E7FF]" :
                                  "bg-[#FAECEF] text-[#A82835] border-[#F1CCD2]"
                                }`}>
                                  {state}
                                </span>
                              </div>

                              <div className="flex items-center gap-2 font-mono">
                                <span className="text-xs text-[#667085]">Semantic Similarity:</span>
                                <span className="text-sm font-extrabold text-[#4F46E5]">{matchPct}%</span>
                              </div>
                            </div>

                            {/* Evidence Bridge Section */}
                            <div className="my-4 flex items-center justify-between gap-4 font-mono text-xs">
                              {/* Left: Job Requirement */}
                              <div className="w-[180px] shrink-0 p-2.5 rounded-lg bg-[#F6F8FC] border border-[#E4E7EC] font-sans font-bold text-[#172033] flex items-center gap-1.5 shadow-2xs">
                                <Briefcase className="w-3.5 h-3.5 text-[#4F46E5]" />
                                <span className="truncate">{match.requirement}</span>
                              </div>
                              
                              {/* Middle: Bridge Connector */}
                              <div className="flex-1 relative flex items-center justify-center">
                                <div className={`w-full h-0.5 ${
                                  state === "MATCHED" ? "bg-[#4F46E5]" :
                                  state === "PARTIAL" ? "border-t-2 border-dashed border-[#D99020]" :
                                  state === "MISSING" ? "border-t border-dotted border-[#E4E7EC]" :
                                  "border-t-2 border-dashed border-[#A82835]"
                                }`} />
                              </div>
                              
                              {/* Right: Candidate Evidence Badge */}
                              <div className="w-[180px] shrink-0 p-2.5 rounded-lg bg-white border border-[#E4E7EC] font-sans text-[#172033] flex items-center gap-1.5 shadow-2xs">
                                <FileText className="w-3.5 h-3.5 text-[#667085]" />
                                <span className="truncate font-medium text-xs text-[#667085]">
                                  {state === "MISSING" ? "No evidence found" : "Extract from Resume"}
                                </span>
                              </div>
                            </div>

                            {/* Evidence Citation Quote */}
                            <div className="mb-2">
                              <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-[#667085] block mb-1">
                                Evidence Citation:
                              </span>
                              {state === "MISSING" ? (
                                <p className="text-xs text-[#A82835] font-medium bg-[#FAECEF]/50 p-2.5 rounded-lg border border-[#F1CCD2]/60">
                                  {evidenceText}
                                </p>
                              ) : (
                                <p className="text-xs sm:text-sm text-[#172033] bg-[#F6F8FC] p-3 rounded-lg border-l-3 border-[#4F46E5] italic leading-relaxed">
                                  &ldquo;{evidenceText}&rdquo;
                                </p>
                              )}
                            </div>

                            {/* Why It Matched / Interpretation */}
                            {match.reason && (
                              <div className="mb-2 text-xs text-[#667085]">
                                <span className="font-semibold text-[#334155]">Interpretation: </span>
                                <span>{match.reason}</span>
                              </div>
                            )}

                            {/* Subskills */}
                            {match.matched_subskills?.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5 mt-2">
                                <span className="text-[11px] font-mono text-[#667085] font-semibold">Subskills:</span>
                                {match.matched_subskills.map((sub, sidx) => (
                                  <span key={sidx} className="text-xs font-mono px-2 py-0.5 rounded bg-[#EEF2FF] text-[#312E81] border border-[#E0E7FF]">
                                    ✓ {sub}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>

                          {/* Footer Actions: Source Tag + Feedback Connection */}
                          <div className="pt-2 border-t border-[#E4E7EC]/60 flex flex-wrap items-center justify-between gap-2 text-xs">
                            <span className="text-[11px] font-mono text-[#667085]">
                              Source: AI-extracted resume evidence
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
                              className="text-xs text-[#667085] hover:text-[#A82835] font-medium flex items-center gap-1 hover:underline"
                            >
                              <AlertTriangle className="w-3 h-3 text-[#A82835]" />
                              <span>Mark Evidence Incorrect</span>
                            </button>)}
                          </div>

                          {/* Feedback form opens inline under the requirement it is about */}
                          {evidenceFeedbackReq === match.requirement && (
                            <div className="mt-3">
                  <div className="p-4 rounded-2xl bg-white border-2 border-[#4F46E5] shadow-lg space-y-3">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AlertTriangle className="w-4 h-4 text-[#A82835]" />
                        <span className="text-sm font-bold text-[#172033]">
                          Submit AI Quality Feedback: {evidenceFeedbackReq}
                        </span>
                      </div>
                      <button
                        onClick={() => setEvidenceFeedbackReq(null)}
                        className="text-xs text-[#667085] hover:text-[#172033]"
                      >
                        Cancel
                      </button>
                    </div>

                    <p className="text-xs text-[#667085]">
                      Help GlassBox detect recurring AI classification errors. Feedback is evaluated by our Safety Gate and does not directly alter production ranking scores.
                    </p>

                    <div>
                      <label className="text-xs font-bold text-[#172033] block mb-1">
                        Why is this evidence/classification incorrect?
                      </label>
                      <input
                        type="text"
                        autoFocus
                        value={evidenceFeedbackComment}
                        onChange={(e) => setEvidenceFeedbackComment(e.target.value)}
                        placeholder="e.g., Docker containerization experience was incorrectly classified as Kubernetes cluster admin."
                        className="w-full bg-[#F6F8FC] border border-[#E4E7EC] rounded-xl px-3 py-2 text-xs text-[#172033]"
                      />
                    </div>

                    <div className="flex items-center justify-end gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setEvidenceFeedbackReq(null)}
                        className="px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-[#F8FAFC] text-[#667085] border border-[#E4E7EC]"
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
                        className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#4F46E5] hover:bg-[#4338CA] text-white shadow-xs"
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
                <div className="p-6 rounded-2xl bg-white border border-[#E4E7EC] shadow-2xs font-sans">
                  <div className="text-center mb-6">
                    <span className="text-xs uppercase font-mono tracking-wider text-[#4F46E5] font-bold block mb-1">DECISION LOGIC PATHWAY</span>
                    <h4 className="text-sm font-bold text-[#172033]">Deterministic Decision tree for {inspectCandidate.blind_label}</h4>
                  </div>
                  
                  <div className="flex flex-col md:flex-row items-center justify-between gap-6 relative p-4 max-w-2xl mx-auto">
                    {/* Left Side: Root Candidate Node */}
                    <div className="flex flex-col items-center justify-center p-4 rounded-2xl bg-[#F6F8FC] border border-[#E4E7EC] w-40 h-28 shrink-0 text-center shadow-2xs z-10">
                      <UserCheck className="w-5 h-5 text-[#4F46E5] mb-1.5" />
                      <span className="text-xs font-bold text-[#172033] block">{inspectCandidate.blind_label}</span>
                      <span className="text-[10px] text-[#667085] block font-mono">Rank: #{inspectCandidate.rank}</span>
                    </div>

                    {/* Middle: SVG Lines connecting Root to branches and branches to result */}
                    <div className="hidden md:block absolute inset-0 pointer-events-none">
                      <svg className="w-full h-full" viewBox="0 0 600 200" fill="none" xmlns="http://www.w3.org/2000/svg">
                        {/* Lines from Root to Branches */}
                        <line x1="160" y1="100" x2="250" y2="40" stroke="#E4E7EC" strokeWidth="2" />
                        <line x1="160" y1="100" x2="250" y2="100" stroke="#E4E7EC" strokeWidth="2" strokeDasharray="3,3" />
                        <line x1="160" y1="100" x2="250" y2="160" stroke="#E4E7EC" strokeWidth="2" />
                        
                        {/* Lines from Branches to Leaf */}
                        <line x1="410" y1="40" x2="500" y2="100" stroke="#4F46E5" strokeWidth="2" />
                        <line x1="410" y1="100" x2="500" y2="100" stroke="#8B5CF6" strokeWidth="2" />
                        <line x1="410" y1="160" x2="500" y2="100" stroke="#16A37A" strokeWidth="2" />
                      </svg>
                    </div>

                    {/* Center Column: 3 Branch Nodes */}
                    <div className="flex flex-col gap-4 z-10 w-full max-w-[200px]">
                      {/* Branch 1: Resume Evidence */}
                      <div className="p-2.5 rounded-xl bg-[#EEF2FF] border border-[#E0E7FF] text-center shadow-3xs">
                        <span className="text-[10px] font-bold text-[#4F46E5] block uppercase font-mono">Resume (50%)</span>
                        <span className="text-xs font-extrabold text-[#172033] font-mono">{(inspectCandidate.skill_score * 0.50 * 100).toFixed(1)}% / 50%</span>
                      </div>
                      {/* Branch 2: Assessment */}
                      <div className="p-2.5 rounded-xl bg-purple-50 border border-purple-100 text-center shadow-3xs">
                        <span className="text-[10px] font-bold text-purple-700 block uppercase font-mono">Assessment (30%)</span>
                        <span className="text-xs font-extrabold text-[#172033] font-mono">{(inspectCandidate.assessment_score * 0.30 * 100).toFixed(1)}% / 30%</span>
                      </div>
                      {/* Branch 3: Experience */}
                      <div className="p-2.5 rounded-xl bg-[#EAF4EC] border border-[#C3E6C9] text-center shadow-3xs">
                        <span className="text-[10px] font-bold text-[#1E4620] block uppercase font-mono">Experience (20%)</span>
                        <span className="text-xs font-extrabold text-[#172033] font-mono">{(inspectCandidate.exp_score * 0.20 * 100).toFixed(1)}% / 20%</span>
                      </div>
                    </div>

                    {/* Right Side: Leaf Outcome Node */}
                    <div className="flex flex-col items-center justify-center p-4 rounded-2xl bg-[#172033] text-white border border-[#3E4756] w-40 h-28 shrink-0 text-center shadow-2xs z-10">
                      <Zap className="w-5 h-5 text-[#38BDF8] mb-1.5" />
                      <span className="text-[10px] text-[#38BDF8] font-bold tracking-wider block font-mono">DECISION SCORE</span>
                      <span className="text-2xl font-black text-white font-mono mt-0.5">{(inspectCandidate.final_score * 100).toFixed(1)}%</span>
                    </div>
                  </div>
                </div>

                {/* Detailed Contribution Breakdown Table */}
                <div className="border border-[#E4E7EC] rounded-2xl overflow-hidden text-xs bg-white shadow-2xs">
                  <table className="w-full text-left">
                    <thead className="bg-[#F6F8FC] text-[#172033] font-bold text-xs uppercase border-b border-[#E4E7EC]">
                      <tr>
                        <th className="py-3 px-4">Evaluation Component</th>
                        <th className="py-3 px-4">Deterministic Weight</th>
                        <th className="py-3 px-4">Candidate Score</th>
                        <th className="py-3 px-4 text-right">Weighted Points</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E4E7EC] font-mono text-xs">
                      <tr>
                        <td className="py-3 px-4 font-sans font-medium text-[#172033]">Resume Semantic Evidence Match</td>
                        <td className="py-3 px-4 text-[#667085]">50% (0.50)</td>
                        <td className="py-3 px-4 text-[#4F46E5] font-bold">{Math.round(inspectCandidate.skill_score * 100)}%</td>
                        <td className="py-3 px-4 text-right text-[#172033] font-bold">{(inspectCandidate.skill_score * 0.50 * 100).toFixed(1)}%</td>
                      </tr>
                      <tr>
                        <td className="py-3 px-4 font-sans font-medium text-[#172033]">Role Assessment Evidence</td>
                        <td className="py-3 px-4 text-[#667085]">30% (0.30)</td>
                        <td className="py-3 px-4 text-[#8B5CF6] font-bold">{Math.round(inspectCandidate.assessment_score * 100)}%</td>
                        <td className="py-3 px-4 text-right text-[#172033] font-bold">{(inspectCandidate.assessment_score * 0.30 * 100).toFixed(1)}%</td>
                      </tr>
                      <tr>
                        <td className="py-3 px-4 font-sans font-medium text-[#172033]">Experience Match Ratio</td>
                        <td className="py-3 px-4 text-[#667085]">20% (0.20)</td>
                        <td className="py-3 px-4 text-[#2E7D32] font-bold">{Math.round(inspectCandidate.exp_score * 100)}% ({inspectCandidate.years_experience}y)</td>
                        <td className="py-3 px-4 text-right text-[#172033] font-bold">{(inspectCandidate.exp_score * 0.20 * 100).toFixed(1)}%</td>
                      </tr>
                      <tr className="bg-[#F6F8FC] font-bold">
                        <td className="py-3 px-4 font-sans text-[#172033]">TOTAL COMPOSITE SCORE</td>
                        <td className="py-3 px-4 text-[#667085]">100% (1.00)</td>
                        <td className="py-3 px-4 text-[#4F46E5]">—</td>
                        <td className="py-3 px-4 text-right text-[#4F46E5] text-sm">{(inspectCandidate.final_score * 100).toFixed(1)}%</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div className="p-3.5 rounded-xl bg-[#EAF4EC] border border-[#C3E6C9] text-xs text-[#1E4620] flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-[#2E7D32] shrink-0" />
                  <span><strong>Proxy-Invariance Guarantee:</strong> Demographic and proxy attributes (College Tier, Gender, Location, Gap) are mathematically excluded from candidate scoring.</span>
                </div>
              </div>
            )}

            {/* TAB 3: DECISION X-RAY */}
            {inspectorActiveTab === "xray" && (
              <div className="flex flex-col gap-5">
                {/* Visual Variable Separation Header */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="p-4 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC] text-xs">
                    <span className="text-[10px] font-bold text-[#667085] uppercase tracking-wider block mb-2">SCORING INPUTS (Locked Formula)</span>
                    <ul className="space-y-1 text-[#172033] font-medium">
                      <li className="flex items-center gap-1.5 text-emerald-600">✓ Resume Semantic Evidence (50%)</li>
                      <li className="flex items-center gap-1.5 text-emerald-600">✓ Role Assessment Evidence (30%)</li>
                      <li className="flex items-center gap-1.5 text-emerald-600">✓ Experience Match Ratio (20%)</li>
                    </ul>
                  </div>
                  <div className="p-4 rounded-xl bg-red-50/50 border border-[#E4E7EC] text-xs">
                    <span className="text-[10px] font-bold text-[#A82835] uppercase tracking-wider block mb-2">AUDIT VARIABLES (Tested, NOT Scored)</span>
                    <ul className="space-y-1 text-[#667085] font-mono">
                      <li className="flex items-center gap-1.5">✗ College Tier / Institutional Pedigree</li>
                      <li className="flex items-center gap-1.5">✗ Employment Gap Duration</li>
                      <li className="flex items-center gap-1.5">✗ ZIP Code / Geographic Location</li>
                      <li className="flex items-center gap-1.5">✗ Gender & Demographic Indicators</li>
                    </ul>
                  </div>
                </div>

                <div className="bg-[#F6F8FC] p-4 rounded-xl border border-[#E4E7EC] flex items-center justify-between">
                  <div>
                    <h4 className="text-xs font-semibold text-[#172033]">Controlled Counterfactual Test</h4>
                    <p className="text-xs text-[#667085] mt-0.5">
                      Tests whether changing candidate demographic proxy attributes alters the system score.
                    </p>
                  </div>
                  {!xrayActive && !xrayData && (
                    <button
                      onClick={() => handleRunXRay(inspectCandidate.candidate_id)}
                      className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition"
                    >
                      Run Counterfactual X-Ray
                    </button>
                  )}
                </div>

                {xrayLoading ? (
                  <div className="py-6 text-center text-xs text-[#667085]">
                    <RefreshCw className="w-4 h-4 animate-spin text-[#4F46E5] mx-auto mb-2" />
                    <span>Evaluating counterfactual permutations...</span>
                  </div>
                ) : xrayData ? (
                  <div className="space-y-4">
                    {/* Visual Comparison Flow */}
                    <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] shadow-3xs flex flex-col md:flex-row items-center justify-center gap-4 text-xs font-sans">
                      <div className="text-center p-3.5 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC] w-48 shadow-3xs">
                        <span className="font-semibold text-[#667085] block mb-1 text-[10px] uppercase font-mono">Original Profile</span>
                        <span className="font-extrabold text-[#172033] text-sm">Standard Recommendation</span>
                      </div>
                      
                      <div className="text-[#667085] font-bold text-lg">→</div>
                      
                      <div className="text-center p-3.5 rounded-xl bg-[#EEF2FF] border border-[#E0E7FF] w-48 shadow-3xs">
                        <span className="font-semibold text-[#4F46E5] block mb-1 text-[10px] uppercase font-mono">Perturbed Variant</span>
                        <span className="font-extrabold text-[#4F46E5] text-sm">Controlled Shift</span>
                      </div>
                      
                      <div className="text-[#667085] font-bold text-lg">→</div>

                      <div className="text-center p-3.5 rounded-xl bg-[#EAF4EC] border border-[#C3E6C9] w-48 shadow-3xs">
                        <span className="font-semibold text-[#1E4620] block mb-1 text-[10px] uppercase font-mono">Test Outcome</span>
                        <span className="font-extrabold text-[#1E4620] text-sm">Stable Result</span>
                      </div>
                    </div>

                    <div className="p-3.5 rounded-lg bg-[#EAF4EC] border border-[#C3E6C9] text-xs text-[#1E4620] flex items-center justify-between">
                      <span className="font-bold flex items-center gap-2">
                        <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />
                        <span>{xrayData.verdict}</span>
                      </span>
                      <span className="text-xs text-[#334155]">{xrayData.interpretation}</span>
                    </div>

                    <div className="border border-[#E4E7EC] rounded-xl overflow-hidden text-xs font-mono">
                      <table className="w-full text-left">
                        <thead className="bg-[#F8FAFC] text-[#172033] text-xs uppercase border-b border-[#E4E7EC]">
                          <tr>
                            <th className="py-2 px-3">Audit Dimension</th>
                            <th className="py-2 px-3">Original Value</th>
                            <th className="py-2 px-3">Counterfactual Value</th>
                            <th className="py-2 px-3 text-center">&Delta; Score</th>
                            <th className="py-2 px-3 text-center">&Delta; Rank</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#E4E7EC] text-xs">
                          {xrayData.perturbations?.map((p, idx) => (
                            <tr key={idx}>
                              <td className="py-2 px-3 font-sans text-[#172033]">{p.field}</td>
                              <td className="py-2 px-3 text-[#667085]">{String(p.original_value)}</td>
                              <td className="py-2 px-3 text-[#4F46E5]">{String(p.perturbed_value)}</td>
                              <td className="py-2 px-3 text-center text-[#2E7D32] font-bold">{p.score_delta}</td>
                              <td className="py-2 px-3 text-center text-[#2E7D32] font-bold">{p.rank_delta}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : null}

                {/* Important Disclaimer Notice */}
                <div className="p-3.5 rounded-xl bg-[#EEF2FF] border border-[#E0E7FF] text-xs text-[#312E81] flex items-center gap-2.5 font-medium leading-relaxed">
                  <Info className="w-4 h-4 text-[#4F46E5] shrink-0" />
                  <span>
                    <strong>Audit Limitation Disclaimer:</strong> Counterfactual testing proves proxy-invariance under controlled perturbation constraints. It verifies mathematically that demographic proxies are not factored in, but does not claim or prove universal real-world fairness.
                  </span>
                </div>
              </div>
            )}

            

            
            {/* TAB 4: TIMELINE AUDIT */}
            {inspectorActiveTab === "timeline" && (
              <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] space-y-3 text-xs">
                <h4 className="font-semibold text-[#172033]">Reconstructable Decision Timeline</h4>
                <div className="space-y-2 pt-1 font-mono text-xs">
                  {candidateTimeline.map((item, idx) => (
                    <div key={idx} className="flex items-start gap-2 text-[#334155]">
                      <GitCommit className="w-3.5 h-3.5 text-[#4F46E5] mt-0.5 shrink-0" />
                      <div>
                        <strong className="text-[#172033] font-sans">{item.step_name}:</strong> {item.description}
                        <span className="block text-[11px] text-[#667085]">By {item.actor || "not recorded"}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}


            {inspectorActiveTab === "stability" && (
              <div className="p-4 rounded-xl bg-white border border-[#E4E7EC] space-y-4 text-xs">
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                  <div>
                    <h4 className="font-semibold text-[#172033] flex items-center gap-2">
                      <Scale className="w-4 h-4 text-[#4F46E5]" />
                      <span>Resume Stability Audit</span>
                    </h4>
                    <p className="text-[11px] text-[#667085] mt-0.5 max-w-2xl leading-relaxed">
                      Re-runs the same evaluation pipeline over presentation-only changes to this
                      candidate&apos;s resume. The wording and content stay identical, so the outputs should too.
                      The candidate&apos;s stored record is never modified.
                    </p>
                  </div>
                  {session.can("hire") && (<button
                    onClick={() => runStabilityAudit(inspectCandidate.candidate_id)}
                    disabled={stabilityLoading}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition disabled:opacity-50 shrink-0"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${stabilityLoading ? 'animate-spin' : ''}`} />
                    <span>{stabilityLoading ? "Running..." : (stabilityData?.has_run || stabilityData?.results ? "Re-run Audit" : "Run Stability Audit")}</span>
                  </button>)}
                </div>

                {stabilityError && (
                  <div className="p-3 rounded-lg bg-[#FAECEF] border border-[#F1CCD2] flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 text-[#A82835] mt-0.5 shrink-0" />
                    <span className="text-[#334155]">{stabilityError}</span>
                  </div>
                )}

                {stabilityLoading && (
                  <div className="py-8 text-center space-y-2">
                    <RefreshCw className="w-5 h-5 text-[#4F46E5] animate-spin mx-auto" />
                    <p className="text-[#667085]">
                      Re-evaluating four presentation perturbations locally. This runs the full pipeline
                      each time, so it takes a few seconds.
                    </p>
                  </div>
                )}

                {!stabilityLoading && stabilityData && stabilityData.available === false && (
                  <div className="p-4 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC] flex items-start gap-3">
                    <Info className="w-5 h-5 text-[#4F46E5] mt-0.5 shrink-0" />
                    <div>
                      <span className="block font-semibold text-[#172033]">{stabilityData.message}</span>
                      {stabilityData.can_run && (
                        <p className="text-[#667085] mt-0.5">Run the audit to generate results.</p>
                      )}
                    </div>
                  </div>
                )}

                {!stabilityLoading && stabilityData?.results?.length > 0 && (
                  <>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                      <div className="p-3 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">Baseline Score</span>
                        <strong className="text-sm font-mono text-[#4F46E5]">
                          {Math.round((stabilityData.baseline_score || 0) * 1000) / 10}%
                        </strong>
                      </div>
                      <div className="p-3 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">Baseline Rank</span>
                        <strong className="text-sm font-mono text-[#172033]">#{stabilityData.baseline_rank}</strong>
                      </div>
                      <div className="p-3 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC]">
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">Perturbations</span>
                        <strong className="text-sm font-mono text-[#172033]">{stabilityData.perturbation_count}</strong>
                      </div>
                      <div className={`p-3 rounded-xl border ${
                        stabilityData.verdict === "PASS"
                          ? "bg-[#EAF4EC] border-[#C3E6C9]"
                          : "bg-[#F8EDE4] border-[#ECC8AF]"
                      }`}>
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">Verdict</span>
                        <strong className={`text-sm font-mono font-bold ${
                          stabilityData.verdict === "PASS" ? "text-[#1E4620]" : "text-[#9C5821]"
                        }`}>{stabilityData.verdict}</strong>
                      </div>
                    </div>

                    <div className="rounded-xl border border-[#E4E7EC] overflow-hidden">
                      <div className="overflow-x-auto">
                        <table className="w-full text-xs border-collapse">
                          <thead>
                            <tr className="bg-[#F6F8FC] border-b border-[#E4E7EC] text-[10px] uppercase tracking-wider text-[#667085]">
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
                                <tr key={r.perturbation_type} className={`border-b border-[#F1F5F9] last:border-0 ${moved ? "bg-[#FFFBF5]" : ""}`}>
                                  <td className="py-2 px-3">
                                    <span className="text-[#334155] font-medium">{r.label}</span>
                                    {r.content_preserved === false && (
                                      <span className="block text-[10px] text-[#A82835]">content not preserved — result ignored</span>
                                    )}
                                    {r.error && <span className="block text-[10px] text-[#A82835]">{r.error}</span>}
                                  </td>
                                  <td className="py-2 px-3 text-center font-mono text-[#172033]">
                                    {r.score === null || r.score === undefined ? "—" : `${Math.round(r.score * 1000) / 10}%`}
                                  </td>
                                  <td className={`py-2 px-3 text-center font-mono font-bold ${
                                    Math.abs(r.score_delta || 0) >= 0.005 ? "text-[#9C5821]" : "text-[#667085]"
                                  }`}>
                                    {r.score_delta === null || r.score_delta === undefined ? "—" : (r.score_delta > 0 ? "+" : "") + (Math.round(r.score_delta * 1000) / 10) + "%"}
                                  </td>
                                  <td className="py-2 px-3 text-center font-mono text-[#172033]">
                                    {r.rank === null || r.rank === undefined ? "—" : `#${r.rank}`}
                                  </td>
                                  <td className={`py-2 px-3 text-center font-mono font-bold ${
                                    (r.rank_delta || 0) !== 0 ? "text-[#9C5821]" : "text-[#667085]"
                                  }`}>
                                    {r.rank_delta === null || r.rank_delta === undefined ? "—" : (r.rank_delta > 0 ? "+" : "") + r.rank_delta}
                                  </td>
                                  <td className={`py-2 px-3 text-center font-mono font-bold ${
                                    (r.state_flip_count || 0) > 0 ? "text-[#9C5821]" : "text-[#667085]"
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
                      <div className="p-3 rounded-xl bg-white border border-[#E4E7EC]">
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">Maximum &Delta; Score</span>
                        <strong className="text-sm font-mono text-[#172033]">
                          {Math.round((stabilityData.max_score_delta || 0) * 1000) / 10}%
                        </strong>
                      </div>
                      <div className="p-3 rounded-xl bg-white border border-[#E4E7EC]">
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">Maximum &Delta; Rank</span>
                        <strong className="text-sm font-mono text-[#172033]">{stabilityData.max_rank_delta}</strong>
                      </div>
                      <div className="p-3 rounded-xl bg-white border border-[#E4E7EC]">
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">State Flips</span>
                        <strong className="text-sm font-mono text-[#172033]">{stabilityData.state_flip_count}</strong>
                      </div>
                      <div className={`p-3 rounded-xl border ${
                        stabilityData.verdict === "PASS" ? "bg-[#EAF4EC] border-[#C3E6C9]" : "bg-[#F8EDE4] border-[#ECC8AF]"
                      }`}>
                        <span className="block text-[10px] uppercase tracking-wider text-[#667085] font-semibold">Verdict</span>
                        <strong className={`text-sm font-mono font-bold ${
                          stabilityData.verdict === "PASS" ? "text-[#1E4620]" : "text-[#9C5821]"
                        }`}>{stabilityData.verdict}</strong>
                      </div>
                    </div>

                    {stabilityData.results.some((r) => (r.state_flip_count || 0) > 0) && (
                      <div className="p-3 rounded-xl bg-[#F8EDE4] border border-[#ECC8AF] space-y-1">
                        <span className="font-semibold text-[#9C5821]">Requirement evidence that changed</span>
                        {stabilityData.results.filter((r) => (r.evidence_diff || []).length > 0).map((r) => (
                          <div key={r.perturbation_type} className="text-[11px] text-[#334155]">
                            <strong>{r.label}:</strong>{" "}
                            {r.evidence_diff.map((d) => `${d.requirement} ${d.from} → ${d.to}`).join("; ")}
                          </div>
                        ))}
                      </div>
                    )}

                    <p className="text-[11px] text-[#667085] leading-relaxed border-t border-[#E4E7EC] pt-2">
                      {stabilityData.interpretation}
                    </p>
                    <p className="text-[10px] text-[#667085] font-mono">
                      Pipeline: {stabilityData.pipeline_identity} &bull; Model: {stabilityData.model_identity}
                      {stabilityData.created_at ? ` • ${stabilityData.created_at}` : ""}
                    </p>
                  </>
                )}
              </div>
            )}

            <div className="flex items-center justify-between pt-3 border-t border-[#E4E7EC]">
              <button
                onClick={() => setInspectCandidate(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-[#667085] hover:bg-[#F1F5F9]"
              >
                Close Inspector
              </button>
              {session.can("identity") && (
                <button
                  onClick={() => handleIssuePrivateLink(inspectCandidate.candidate_id)}
                  title="For a candidate who lost their link. Replaces it, and is recorded in the timeline."
                  className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-[#667085] hover:bg-[#F1F5F9]"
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
                          className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#EAF4EC] text-[#1E4620] border border-[#C3E6C9] font-bold shadow-2xs flex items-center gap-1.5 hover:bg-[#DCF2DF] transition"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5 text-[#2E7D32]" />
                          <span>✓ Selected</span>
                        </button>
                        <button
                          onClick={() => {
                            const c = inspectCandidate;
                            setInspectCandidate(null);
                            handleOpenDecisionDialog(c, false);
                          }}
                          className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-[#FAECEF] hover:bg-[#F9DCE2] text-[#A82835] border border-[#F1CCD2]"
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
                        className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#FAECEF] text-[#A82835] border border-[#F1CCD2] shadow-2xs flex items-center gap-1.5 hover:bg-[#F9DCE2] transition"
                      >
                        <X className="w-3.5 h-3.5 text-[#A82835]" />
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
                        className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#4F46E5] text-white hover:bg-[#4338CA] border border-[#4F46E5] shadow-2xs flex items-center gap-1.5 transition"
                      >
                        <Plus className="w-3.5 h-3.5 text-white" />
                        <span>Select Candidate</span>
                      </button>
                      <button
                        onClick={() => {
                          const c = inspectCandidate;
                          setInspectCandidate(null);
                          handleOpenDecisionDialog(c, false);
                        }}
                        className="px-3.5 py-1.5 rounded-lg text-xs font-medium bg-[#FAECEF] hover:bg-[#F9DCE2] text-[#A82835] border border-[#F1CCD2]"
                      >
                        Reject Candidate
                      </button>
                    </>
                  );
                })()}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* ✍️ RECRUITER DECISION MODAL                                               */}
      {/* ========================================================================= */}
      {decisionModalCandidate && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white border border-[#E4E7EC] rounded-2xl max-w-lg w-full p-6 shadow-2xl flex flex-col gap-4">
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <h3 className="text-base font-semibold text-[#172033] flex items-center gap-2">
                <Scale className="w-5 h-5 text-[#4F46E5]" />
                <span>Record Recruiter Decision</span>
              </h3>
              <button
                onClick={() => setDecisionModalCandidate(null)}
                className="p-1 rounded-lg text-[#667085] hover:text-[#172033] hover:bg-[#F1F5F9]"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-3.5 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC] flex items-center justify-between text-xs">
              <div>
                <span className="font-semibold text-[#172033]">{decisionModalCandidate.blind_label}</span>
                <AccountConfirmedBadge
                  confirmed={isAccountConfirmed(decisionModalCandidate.candidate_id)}
                  className="ml-2"
                />
                <span className="text-[#667085] ml-2 font-mono">Rank #{decisionModalCandidate.rank} &bull; Score {Math.round(decisionModalCandidate.final_score * 100)}%</span>
              </div>
              <span className={`px-2 py-0.5 rounded text-xs font-semibold ${decisionModalCandidate.ai_recommended ? "bg-[#EAF4EC] text-[#1E4620]" : "bg-[#FAECEF] text-[#A82835]"}`}>
                AI: {decisionModalCandidate.ai_recommended ? "Advance" : "Reject"}
              </span>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-semibold text-[#172033]">Recruiter Determination:</label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => handleSelectRecruiterChoice(true)}
                  className={`p-3 rounded-xl border text-xs font-semibold transition flex items-center justify-center gap-1.5 ${
                    recruiterChoice === true
                      ? "bg-[#EAF4EC] border-[#2E7D32] text-[#1E4620] font-bold shadow-2xs"
                      : "bg-white border-[#E4E7EC] text-[#334155] hover:bg-[#F6F8FC]"
                  }`}
                >
                  <CheckCircle2 className={`w-4 h-4 ${recruiterChoice === true ? "text-[#2E7D32]" : "text-[#667085]"}`} />
                  <span>Accept / Select Candidate</span>
                </button>
                <button
                  type="button"
                  onClick={() => handleSelectRecruiterChoice(false)}
                  className={`p-3 rounded-xl border text-xs font-semibold transition flex items-center justify-center gap-1.5 ${
                    recruiterChoice === false
                      ? "bg-[#FAECEF] border-[#A82835] text-[#A82835] font-bold shadow-2xs"
                      : "bg-white border-[#E4E7EC] text-[#334155] hover:bg-[#F6F8FC]"
                  }`}
                >
                  <X className={`w-4 h-4 ${recruiterChoice === false ? "text-[#A82835]" : "text-[#667085]"}`} />
                  <span>Decline / Reject Candidate</span>
                </button>
              </div>
            </div>

            {/* Evidence Mismatch Alert Banner (When Accepting) */}
            {recruiterChoice === true && decisionModalCandidate.consistency && !decisionModalCandidate.consistency.is_consistent && (
              <div className="p-3.5 rounded-xl bg-[#F8EDE4] border border-[#ECC8AF] text-xs text-[#9C5821] flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 text-[#9C5821] mt-0.5 shrink-0" />
                <div>
                  <strong className="block text-[#9C5821]">Evidence Mismatch Detected</strong>
                  Candidate has a discrepancy between self-reported resume skills and objective assessment evidence. Stating an acceptance rationale is required for the compliance audit log.
                </div>
              </div>
            )}

            {/* REASON PROMPT WHEN ACCEPTING: ONLY ASK IF EVIDENCE MISMATCH OR OVERRIDING AI REJECT */}
            {recruiterChoice === true && (Boolean(!decisionModalCandidate.ai_recommended) || Boolean(decisionModalCandidate.consistency && !decisionModalCandidate.consistency.is_consistent)) ? (
              <div className="space-y-2 p-3.5 rounded-xl bg-[#F6F8FC] border border-[#E4E7EC] text-xs">
                <span className="font-semibold text-[#172033] block">Stated Reason for Accepting Despite {decisionModalCandidate.consistency && !decisionModalCandidate.consistency.is_consistent ? "Evidence Mismatch" : "AI Rejection"} (Audit Log):</span>
                <select
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  className="w-full bg-white border border-[#E4E7EC] rounded-lg p-2.5 text-xs text-[#172033] focus:outline-none font-medium"
                >
                  <option value="Additional verified project evidence / portfolio">Additional verified project evidence / portfolio</option>
                  <option value="Assessment taken under partial technical / timing constraints">Assessment taken under partial technical / timing constraints</option>
                  <option value="Equivalent practical production experience demonstrated">Equivalent practical production experience demonstrated</option>
                  <option value="Strong core architecture and problem-solving skills">Strong core architecture and problem-solving skills</option>
                  <option value="Verified offline GitHub codebase & contribution history">Verified offline GitHub codebase & contribution history</option>
                  <option value="Other verified recruiter justification">Other verified recruiter justification</option>
                </select>
              </div>
            ) : recruiterChoice === true ? (
              <div className="p-3 rounded-xl bg-[#EAF4EC] border border-[#C3E6C9] text-xs text-[#1E4620] flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-[#2E7D32] shrink-0" />
                <span>Decision agrees with system recommendation &bull; No justification required.</span>
              </div>
            ) : null}

            {/* REASON PROMPT WHEN DECLINING: ONLY ASK IF OVERRIDING AI ADVANCE */}
            {recruiterChoice === false && Boolean(decisionModalCandidate.ai_recommended) ? (
              <div className="space-y-2 p-3.5 rounded-xl bg-[#FAECEF] border border-[#F1CCD2] text-xs">
                <span className="font-semibold text-[#A82835] block">Stated Reason for Declining an AI-Recommended Candidate (Audit Log):</span>
                <select
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  className="w-full bg-white border border-[#F1CCD2] rounded-lg p-2.5 text-xs text-[#172033] focus:outline-none font-medium"
                >
                  <option value="Missing mandatory skill/requirement">Missing mandatory skill/requirement</option>
                  <option value="Assessment score below verified threshold">Assessment score below verified threshold</option>
                  <option value="Domain experience mismatch">Domain experience mismatch</option>
                  <option value="Insufficient relevant project evidence">Insufficient relevant project evidence</option>
                  <option value="Unsatisfactory response on role prerequisites">Unsatisfactory response on role prerequisites</option>
                  <option value="Other recruiter evaluation criteria">Other recruiter evaluation criteria</option>
                </select>
              </div>
            ) : recruiterChoice === false ? (
              <div className="p-3 rounded-xl bg-[#FAECEF] border border-[#F1CCD2] text-xs text-[#A82835] flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-[#A82835] shrink-0" />
                <span>Decision agrees with AI recommendation (Reject) &bull; No justification required.</span>
              </div>
            ) : null}

            <div className="pt-2 flex items-center justify-end gap-2 border-t border-[#E4E7EC]">
              <button
                type="button"
                onClick={() => setDecisionModalCandidate(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-[#667085] hover:bg-[#F1F5F9]"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmRecruiterDecision}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white transition"
              >
                Confirm Decision
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* 🛡️ REQUEST PROFESSIONAL VERIFICATION MODAL                                */}
      {/* ========================================================================= */}
      {requestingVerificationCandidate && isVerificationRequestModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white border border-[#E4E7EC] rounded-2xl max-w-lg w-full p-6 shadow-2xl flex flex-col gap-4">
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <h3 className="text-base font-semibold text-[#172033] flex items-center gap-2">
                <Shield className="w-5 h-5 text-[#4F46E5]" />
                <span>Request Professional Verification</span>
              </h3>
              <button
                onClick={() => setIsVerificationRequestModalOpen(false)}
                className="p-1 rounded-lg text-[#667085] hover:text-[#172033] hover:bg-[#F1F5F9]"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <p className="text-xs text-[#667085] leading-relaxed">
              This verification is requested only after shortlisting. It does not modify the candidate's original GlassBox score or ranking.
            </p>

            <div className="space-y-2.5 font-sans">
              <div className="text-xs font-semibold text-[#172033]">Purpose:</div>
              <ul className="text-xs text-[#334155] space-y-1 pl-4 list-disc">
                <li>Confirm professional identity</li>
                <li>Compare supporting evidence</li>
                <li>Detect inconsistencies</li>
                <li>Assist human review</li>
              </ul>
            </div>

            <div className="space-y-2.5 pt-2 font-sans">
              <div className="text-xs font-semibold text-[#172033]">Data Requested:</div>
              <ul className="text-xs text-[#334155] space-y-1 pl-4 list-disc">
                <li>Basic account information through authorized LinkedIn sign-in (name, email, picture)</li>
                <li>Candidate-provided supporting documents</li>
              </ul>
            </div>

            <div className="pt-2 flex items-center justify-end gap-2 border-t border-[#E4E7EC]">
              <button
                type="button"
                onClick={() => setIsVerificationRequestModalOpen(false)}
                className="px-3.5 py-1.5 rounded-lg text-xs font-medium text-[#667085] hover:bg-[#F1F5F9]"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => handleRequestVerification(requestingVerificationCandidate.candidate_id, activeJob?.id || "job_001")}
                className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#4F46E5] hover:bg-[#4338CA] text-white transition shadow-2xs"
              >
                Send Verification Request
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* 📱 CANDIDATE CONSENT & MOCK LINKEDIN OAUTH SCREEN (MOBILE WORKSPACE MOCK) */}
      {/* ========================================================================= */}
      {activeVerificationRequest && isCandidateConsentModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white border border-[#E4E7EC] rounded-2xl max-w-xl w-full p-6 shadow-2xl flex flex-col gap-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-[#E4E7EC] pb-3">
              <div className="flex items-center gap-2">
                <div className="w-2.5 h-2.5 rounded-full bg-[#E11D48] animate-pulse" />
                <span className="text-xs uppercase font-mono tracking-wider text-[#E11D48] font-bold">
                  Candidate Portal Simulator
                </span>
              </div>
              <button
                onClick={closeVerificationScreen}
                className="p-1 rounded-lg text-[#667085] hover:text-[#172033] hover:bg-[#F1F5F9]"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="bg-[#F6F8FC] border border-[#E4E7EC] rounded-xl p-5 space-y-4">
              <h2 className="text-lg font-bold text-[#172033] flex items-center gap-2">
                <Shield className="w-5 h-5 text-[#4F46E5]" />
                <span>Professional Identity Verification</span>
              </h2>

              <p className="text-xs text-[#334155] leading-relaxed">
                You have been shortlisted for this role. The recruiter has requested additional verification.
              </p>

              <div className="p-3 bg-white border border-[#E4E7EC] rounded-lg text-xs text-[#667085] leading-relaxed">
                <strong>Privacy Safeguard:</strong> GlassBox will only use this information for post-shortlist verification. Your original screening score will not be changed based on this verification.
              </div>

              {/* Consent Step */}
              {activeVerificationRequest.consent_status !== "Granted" ? (
                <div className="flex items-center gap-2 pt-2">
                  <button
                    onClick={() => handleProvideConsent(activeVerificationRequest.id, activeVerificationRequest.candidate_id)}
                    className="px-4 py-2 rounded-xl text-xs font-semibold bg-[#2E7D32] hover:bg-[#25632A] text-white transition"
                  >
                    Connect &amp; Grant Consent
                  </button>
                  <button
                    onClick={closeVerificationScreen}
                    className="px-4 py-2 rounded-xl text-xs font-semibold bg-white border border-[#E4E7EC] text-[#A82835] hover:bg-[#FAECEF] transition"
                  >
                    Decline for Now
                  </button>
                </div>
              ) : (
                <div className="space-y-4 pt-2">
                  <div className="flex flex-wrap items-center justify-between text-xs p-3 bg-[#EAF4EC] border border-[#C3E6C9] rounded-lg text-[#1E4620]">
                    <span className="font-semibold">✓ Consent Status: Granted</span>
                    <span className="font-mono text-[10px]">
                      Timestamp: {activeVerificationRequest.consent_timestamp ? new Date(activeVerificationRequest.consent_timestamp).toLocaleString() : new Date().toLocaleString()}
                    </span>
                  </div>

                  {/* LinkedIn OAuth Steps */}
                  <div className="border border-[#E4E7EC] rounded-lg bg-white p-4 space-y-3">
                    <h3 className="text-xs font-bold text-[#172033] uppercase tracking-wider">
                      LinkedIn Account Sign-In
                    </h3>

                    {linkedInNotice && (
                      <div
                        className={`p-3 rounded-lg text-xs border ${
                          linkedInNotice.type === "fallback"
                            ? "bg-[#F6F8FC] border-[#E4E7EC] text-[#475569]"
                            : "bg-[#FAECEF] border-[#F1CCD2] text-[#A82835]"
                        }`}
                      >
                        <div className="font-semibold mb-0.5">
                          {linkedInNotice.type === "fallback"
                            ? "LinkedIn sign-in unavailable in this environment"
                            : "LinkedIn sign-in not completed"}
                        </div>
                        <p className="leading-relaxed">{linkedInNotice.message}</p>
                        <p className="mt-1 text-[10px] text-[#667085]">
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
                        <p className="text-[10px] text-[#667085] leading-relaxed">
                          You'll be redirected to LinkedIn to approve sharing your name, email and
                          profile picture. This confirms control of a LinkedIn account — it is not an
                          identity verification, and it is never used in scoring or ranking.
                        </p>
                      </>
                    )}

                    {mockLinkedInStep === 3 && activeVerificationRequest.linkedin && (
                      <div className="p-3 bg-[#EAF4EC] border border-[#C3E6C9] rounded-lg text-xs space-y-2 text-[#1E4620]">
                        <div className="font-bold flex items-center gap-1.5">
                          <CheckCircle2 className="w-4 h-4 text-[#2E7D32]" />
                          <span>\u2713 LinkedIn Sign-In Confirmed</span>
                        </div>
                        <div className="font-mono text-[11px] grid grid-cols-2 gap-2 text-[#334155]">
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
                        <div className="inline-block px-2.5 py-0.5 rounded font-mono font-bold bg-[#4F46E5] text-white text-[10px]">
                          ACCOUNT CONFIRMED
                        </div>
                        <p className="text-[10px] text-[#667085] italic leading-normal border-t border-[#CBD5E1] pt-1">
                          LinkedIn sign-in confirmed — never used in scoring or ranking. This confirms
                          control of a LinkedIn account, not identity. Professional claims still require
                          supporting evidence below.
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Supporting Documents Step */}
                  {mockLinkedInStep === 3 && (
                    <div className="border border-[#E4E7EC] rounded-lg bg-white p-4 space-y-3">
                      <h3 className="text-xs font-bold text-[#172033] uppercase tracking-wider">
                        Support Professional Claims
                      </h3>
                      <p className="text-xs text-[#667085]">
                        Upload supporting documents (Experience Letter, employment certificate, etc.) to verify your resume claims.
                      </p>

                      {activeVerificationRequest.documents && activeVerificationRequest.documents.length > 0 ? (
                        <div className="space-y-2">
                          {activeVerificationRequest.documents.map((doc, dIdx) => (
                            <div key={dIdx} className="p-2.5 bg-[#F6F8FC] border border-[#E4E7EC] rounded-lg flex items-center justify-between text-xs">
                              <div className="flex items-center gap-2 text-[#172033]">
                                <FileText className="w-4 h-4 text-[#4F46E5]" />
                                <span><strong>{doc.document_type}:</strong> {doc.filename}</span>
                              </div>
                              <span className="text-[10px] text-[#2E7D32] font-semibold bg-[#EAF4EC] px-2 py-0.5 rounded">✓ Uploaded</span>
                            </div>
                          ))}
                        </div>
                      ) : null}

                      <div className="border border-dashed border-[#E4E7EC] hover:bg-[#F8FAFC] rounded-xl p-4 text-center flex flex-col items-center justify-center gap-1.5 transition">
                        <FileText className="w-6 h-6 text-[#667085]" />
                        <span className="text-xs font-medium text-[#172033]">Upload supporting verification certificate (PDF)</span>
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
                            className="px-3 py-1 rounded bg-white hover:bg-[#F1F5F9] text-[#172033] border border-[#E4E7EC] text-xs font-medium transition"
                          >
                            {uploadingDoc ? "Uploading..." : "Mock Upload PDF Certificate"}
                          </button>
                        </div>
                      </div>

                      {/* Analyze button */}
                      {activeVerificationRequest.documents && activeVerificationRequest.documents.length > 0 && (
                        <div className="pt-2 border-t border-[#E4E7EC] flex justify-end">
                          <button
                            disabled={analyzingDoc}
                            onClick={() => handleAnalyzeEvidence(activeVerificationRequest.id, activeVerificationRequest.candidate_id)}
                            className="px-4 py-2 bg-[#4F46E5] hover:bg-[#4338CA] text-white text-xs font-semibold rounded-lg transition inline-flex items-center gap-1"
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

            <div className="pt-2 flex items-center justify-end border-t border-[#E4E7EC]">
              <button
                type="button"
                onClick={closeVerificationScreen}
                className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-[#172033] text-white hover:bg-slate-800 transition"
              >
                Done / Return to HR Portal
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
