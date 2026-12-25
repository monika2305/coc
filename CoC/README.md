# GLASS BOX — The Auditable Hiring Decision Layer

**Team**: ArchiTechs  
**Hackathon**: Code O'Clock  
**Problem Statement 5**: De-biasing the Hiring Process  

> *"Don't just trust the hiring recommendation. See the evidence. Challenge the decision. Reveal identity only when needed. Audit what happens next."*

**Core Product Workflow**:
> **HIDE → RANK → EXPLAIN → CHALLENGE → REVEAL → AUDIT**

---

## 1. Product Story & Key Features

Glass Box is engineered from first principles as an auditable, blind screening decision layer with **zero external or paid APIs**.

```
JOB DESCRIPTION
      │
      ▼
RESUME UPLOAD
      │
      ▼
IDENTITY & PII ISOLATION (Masked)
      │
      ▼
BLIND SCREENING (Job-Relevant Evidence Only)
      │
      ▼
EXPLAINABLE RANKING (50% Resume Skills + 30% Assessment + 20% Experience)
      │
      ▼
DECISION X-RAY (Counterfactual Proxy Sensitivity)
      │
      ▼
CONTROLLED IDENTITY REVEAL (Candidate Unmasking)
      │
      ▼
RECRUITER OVERRIDE AUDITOR (Fisher's Exact Test & Divergence Tracking)
```

### Architectural Principles:
1. **Blind Screening & Identity Isolation**:
   - **Decision Features** *(Used for Ranking)*: Verified technical skills overlap, years of experience, and resume evidence snippets.
   - **Identity & Audit Attributes** *(Isolated in Secure Store; Masked from Ranker)*: Name, email, phone, location/ZIP, college institution/tier, and employment gap duration.
2. **Deterministic & Explainable Scorer**:
   - Explicit formula: $\text{final\_score} = 0.50 \times \text{resume\_skill\_match} + 0.30 \times \text{assessment\_score} + 0.20 \times \min(\text{exp} / \text{min\_exp}, 1.0)$ (weights from `EvaluationCriteria` in `engine.py`).
   - Decomposes every score into matched skills, missing skills, and exact mathematical point contributions.
3. **Decision X-Ray (Counterfactual Proxy-Sensitivity Testing)**:
   - Evaluates whether perturbing audit-only attributes while holding qualifications constant alters the recommendation.
   - Verdicts: **`PROXY-STABLE`** (*"Changing tested audit attributes did not change this recommendation."*) or **`POTENTIAL PROXY SENSITIVITY`**.
4. **Controlled Identity Reveal**:
   - Names and PII remain masked during initial screening (`Candidate #01`, `Candidate #02`).
   - Recruiter can unmask candidate identity on-demand for later-stage evaluation via the `[ Reveal Identity ]` action.
5. **Override Auditor & Decision Divergence**:
   - Evaluates recruiter overrides against system recommendations across proxy groups using **Fisher's exact test** ($p < 0.05$ flags statistical disparity).
   - Tracks **Decision Divergence** (whether recruiter decisions change after identity exposure).

6. **Named Actors**:
   - Every audit event records who acted: a named HR user, the candidate, or the system.
   - Actions by someone signed in carry their name and email. Without signing in, a typed name is stored as *self-declared*, and an action with no name is recorded as "Unidentified HR user".
7. **Tamper-Evident Audit Ledger** (`repositories/ledger.py`):
   - Each event is sealed into a SHA-256 hash chain in the same transaction. The database refuses updates and deletes on it, and verification also catches timeline events that were edited, removed or added behind the application.
   - The latest hash is printed in every audit report. Checking a saved hash later exposes a ledger that was rebuilt or cut short. **Without a saved hash, someone with full database access could rebuild the chain undetected.**
8. **Impact Ratios** (`fairness.py`):
   - Selection and scoring rates by group, using the arithmetic published for New York City's Local Law 144. A ratio under 0.80 asks for human review. Groups under 5 people are hidden.
   - This is an internal check, not an independent bias audit, and never feeds back into scoring.
9. **Candidate Explanation & Human Review** (`explanation.py`):
   - After applying, candidates see how each part of their result was reached and what would change it, computed by re-running the real scoring engine. They can ask a person to look again.
10. **Decide First** (`repositories/decide_first.py`):
    - A recruiter judges up to six anonymous applicants before GlassBox shows any score. The first choice is sealed in the ledger, then the score appears and they keep or change their mind, saying whether it was the evidence or the score.
    - Overrides only show recruiters who disagree with the score. This shows those who follow it. The page is never sent the score, rank or candidate id early, and nothing here selects or rejects anyone.
    - Scores within 2 points of the cut-off are "too close to call": GlassBox gives no recommendation and leaves them out of the totals. The Override Auditor follows the same rule: those decisions are recorded, but never tested as overrides.
    - For every recorded decision, the server looks up the recommendation, rank, group and reveal state itself. The browser sends only the choice and the reason. If someone decides on the same person again, only the latest decision is tested; the earlier ones stay in the log.
    - Limit: someone who studied the ranking first may recognise an applicant from the evidence.
11. **Hidden Text Is Never Credited** (`resume_files.py`):
    - Resumes (PDF or Word) are read the way a person sees them. White, transparent, tiny, covered or off-page text is kept apart, earns nothing, and the recruiter and the applicant are both told how many words were hidden. It is a reason to look, not an accusation: templates can contain it.
    - Limit: text hidden under a photograph, or white text over a dark picture that a scan covers, may not be caught.
12. **No Invented Data**:
    - When a resume does not state skills or work dates, none are credited and the file is flagged for a person. Uploaded verification documents are never marked verified until someone says they read them.

---

## 2. Quick Start & Startup Sequence

### Prerequisites
- Python 3.10+
- Node.js 18+ and npm

### 1. Backend Startup
```bash
# In project root:
pip install -r requirements.txt

# Start FastAPI server on port 8000
uvicorn api:app --reload --port 8000
```
- API Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/health`

### 2. Frontend Startup
```bash
# In frontend directory:
cd frontend
npm install
npm run dev
```
- Web Application UI: `http://localhost:5173`

---

## 3. The Signature 2-Minute Demo (For Judges)

1. **Step 1: Open Landing Page** (`http://localhost:5173`)
   - Show the Glass Box landing page: *"See through the hiring decision."*
   - Click **Load Demo** as an admin. It loads 32 invented candidates: 20 for the Senior Backend Engineer job and 12 for the Machine Learning Engineer job. Everyone starts blind.
2. **Step 2: Blind Screening Dashboard**
   - Point out the active status: **`🔒 BLIND SCREENING ACTIVE`**.
   - Show candidates listed blindly as **`Candidate #01`**, **`Candidate #02`**, etc. (Names, contact info, and photos are masked).
   - Highlight that ranking is based **strictly on job-relevant skills & experience**.
3. **Step 3: Decision Inspector**
   - Click **`[ Inspect ]`** on **Candidate #02** (Rank #3, 91% Match).
   - Read **Where this comes from**: each line of evidence names its source (written for the demo, picked out by keyword rules, uploaded, or Gemini), and the window names what matched it to the skills.
   - Show the exact breakdown: Skills Match (88%), Experience (100%), and extracted resume evidence snippets.
4. **Step 4: Decision X-Ray**
   - Inside the inspector, click **`[ Open Decision X-Ray ]`**.
   - Show the **Controlled Perturbation Matrix**: perturbing Employment Gap (`18m` $\rightarrow$ `0m`) and College Tier (`Tier 3` $\rightarrow$ `Tier 1`) results in $\Delta \text{score} = 0$ and $\Delta \text{rank} = 0$.
   - Highlight the **`PROXY-STABLE`** verdict banner.
5. **Step 5: Controlled Identity Reveal**
   - Click **`[ Reveal Identity ]`** $\rightarrow$ Candidate #02 is revealed as **Marcus Vance** (`marcus.vance@example.com`, Detroit, MI).
6. **Step 6: Recruiter Decision & Override Logging**
   - Click **`[ Reject Candidate ]`** $\rightarrow$ the system alerts: *"You are overriding the system recommendation."*
   - Select reason *"Resume or interview discrepancy"* and click **`Confirm Decision`**.
7. **Step 7: Override Auditor & Decision Divergence**
   - Switch to the **`Override Auditor`** tab $\rightarrow$ click **`[ Run Audit Test ]`**.
   - Inspect the **$2 \times 2$ Contingency Table**, override-away rates, and **Fisher's exact test $p$-value** ($p = 0.000583$).
   - Show the **Identity Reveal Audit** tracking post-reveal decision changes.
8. **Step 8: Accountability**
   - Type a name in the header first, so your actions carry it. Open the **`Accountability`** tab.
   - Show the ledger verdict, who did what, and the impact ratios. Copy the latest hash.
   - Open **`Decide first`** and judge a few applicants before seeing their scores. The choices appear in the ledger.
   - Optional: edit a row of `candidate_timeline` with any SQLite tool, press **`Check again`**, and the changed event is named.
   - Conclude with the core workflow: **HIDE → RANK → EXPLAIN → CHALLENGE → REVEAL → AUDIT**.

---

## 4. Responsible AI Disclosures

1. **Signals, Not Proof**:
   Counterfactual score shifts and statistical disparities are investigative review signals; they do not constitute legal proof of discrimination.
2. **Controlled Synthetic Demonstration Data**:
   The prototype utilizes a labeled controlled synthetic dataset to safely demonstrate auditing capabilities.
3. **Human Primacy**:
   Glass Box supports human decision-makers with transparency; it never automates final employment decisions.

---

## 5. Configuration & Handover

**Not ready for real candidate data yet.** Once an account exists, the HR workspace requires signing in and every endpoint checks the person's role (`access.py`). Candidates need no account: applying gives them a private link, and only that link opens their application or acts on it. The database stores its hash, not the link, and a recruiter can replace a lost one from the candidate inspector, which is recorded in the timeline. Before the first account exists, someone on the local machine can still open demo candidates without a link. Requests are limited per account, or per network address for anyone not signed in: 300 a minute overall, 40 AI or bulk requests per 10 minutes, and 60 applications an hour (`limits.py`). Counts are kept in one server process, so run a single worker. If a reverse proxy sits on another machine, start uvicorn with `--forwarded-allow-ips` set to the proxy's address, or everyone will share one limit. Serve over HTTPS before deploying.

### Accounts

Until the first account exists, GlassBox runs as an open local demo and only sensitive actions are limited to this machine (`security.py`). Creating an account turns sign-in on for good.

| Role | Can do | Cannot do |
|---|---|---|
| `admin` | Everything below except individual declarations; also the scoring formula and demo data | Read one person's declared community or disability |
| `recruiter` | Hire: roles, uploads, decisions, Decide first, reveals, verification | Close a candidate's review request, see group rates |
| `reviewer` | Read decisions and group rates, answer review requests | See revealed names, change decisions |
| `compliance` | Read group rates and individual declarations | See revealed names, change decisions |

There is no public sign-up. Create accounts on the server; the password is typed at a hidden prompt:

```bash
python manage_users.py add you@example.com "Your Name" --role admin
python manage_users.py list
```

`role you@example.com reviewer` changes a role at once. `password`, `suspend` and `restore` take an email and end that person's sessions where needed. Sessions last 12 hours. The console and API must share a hostname (both `localhost`, or both `127.0.0.1`) for the sign-in cookie to be sent.

### Tests
Each suite is a standalone script using its own temporary database:
```bash
python tests/test_accountability.py
```

### Prerequisites
- **Python**: Version 3.10 or 3.11
- **Node.js**: Version 18 or higher (with npm)
- **API Accounts**: Google AI Studio Account (for Gemini Generative API key)

### Public demo
Set `GLASSBOX_PUBLIC_DEMO=on` on a server that holds only invented data. Visitors then choose a role instead of typing a password, and the sample data loads by itself whenever the server starts empty (`demo_mode.py`). All visitors share one workspace. The scoring formula cannot be changed there, and the setting is ignored once a real account exists. Our own demo server, listed in `DEMO_HOSTS`, has it on by default; set it to `off` there to stop it.

On Vercel the site reaches the API through its own `/api` address, which `frontend/vercel.json` forwards to the Render server. Change the address there if the server moves. The sign-in cookie needs this, because browsers drop it when the page and the API are on different sites. All visitors then reach the server through Vercel, so people who are not signed in share one request limit.

### Environment Variables & Settings
The application relies on a `.env` file at the backend root directory (`CoC/`) to read configurations:
- `GEMINI_API_KEY`: Google Gemini API credentials (obtained from [Google AI Studio](https://aistudio.google.com/)).
- `GEMINI_MODEL`: Specifies which Google Gemini model to query (defaults to `gemini-1.5-flash`). Supported models include `gemini-1.5-flash`, `gemini-1.5-pro`, and `gemini-3.6-flash`.
- `DATABASE_URL`: Location of the SQLite local database file (defaults to `sqlite:///clearhire.db`).
- `ALLOWED_ORIGINS`: Comma-separated allowed CORS domains (defaults to the local frontend, `http://localhost:5173` and `http://127.0.0.1:5173`).
- `VITE_API_BASE_URL` (Frontend): Client environment variable pointing to the running backend URL (defaults to `http://localhost:8000`). Ignored on Vercel.

### Installation & API Setup Sequence
1. Clone or copy the GlassBox project:
   ```bash
   git clone <repository>
   cd CoC
   ```
2. Create the local `.env` configuration file from the provided template:
   ```bash
   cp .env.example .env
   ```
3. Open `.env` and add your company's `GEMINI_API_KEY` (ensure no quotes are used and no spaces exist around the key).
4. Install backend dependencies and initialize the SQLite database:
   ```bash
   pip install -r requirements.txt
   ```
5. Install frontend dependencies:
   ```bash
   cd frontend
   npm install
   cd ..
   ```

### Running the Application
1. **Start the Backend FastAPI Service**:
   ```bash
   # From root directory:
   uvicorn api:app --reload --port 8000
   ```
2. **Start the Frontend Vite Development Server**:
   ```bash
   # From frontend directory:
   cd frontend
   npm run dev
   ```

### Troubleshooting common issues
- **"Gemini API key is not configured"**:
  Ensure that you copied `.env.example` to `.env` in the backend root directory (`CoC/`) and that the key value is populated. Restart the backend server after any `.env` file change.
- **"Invalid Gemini API key"**:
  Verify the key copied from Google AI Studio is correct, active, and has not been revoked.
- **"Gemini API quota exceeded or rate limited"**:
  The request was throttled by Google. Verify your API usage limits in Google AI Studio.
- **"Backend not reachable / Frontend cannot connect to backend"**:
  Ensure the backend server is running on port 8000. If deploying to custom hosts, update `VITE_API_BASE_URL` in `.env` (prefixed with `VITE_` in Vite builds) and specify the permitted URL in the backend's `ALLOWED_ORIGINS`.
- **Database initialization problems**:
  SQLite database is auto-created as `clearhire.db` upon initial API startup. Ensure the directory has appropriate write permissions.
