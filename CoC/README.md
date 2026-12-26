# GLASS BOX — The Auditable Hiring Decision Layer

**Team**: ArchiTechs  
**Hackathon**: Code O'Clock  
**Problem Statement 5**: De-biasing the Hiring Process  

> *"Don't just trust the hiring recommendation. See the evidence. Challenge the decision. Reveal identity only when needed. Audit what happens next."*

**Core Product Workflow**:
> **HIDE → RANK → EXPLAIN → CHALLENGE → REVEAL → AUDIT**

---

## 1. Product Story & Key Features

Glass Box is engineered from first principles as an auditable, blind screening decision layer. Scoring and ranking never call an outside service. Gemini is optional: it reads job descriptions, helps screen recruiter feedback and summarises it, and GlassBox still runs without a key. The API also has an optional Gemini resume analysis (`POST /ai/analyze-resume`), which no screen uses and which never affects a score.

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
   - Going against a recommendation needs a reason in the recruiter's own words. The server refuses without one.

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
   - After applying, candidates see how each part of their result was reached and what would change it, computed by re-running the real scoring engine. They can ask a person to look again. When recording a decision, a recruiter can write to the applicant, who reads it with the outcome on their private page. If the decision changes, the old message disappears.
10. **Decide First** (`repositories/decide_first.py`):
    - A recruiter judges up to six anonymous applicants before GlassBox shows any score. The first choice is sealed in the ledger, then the score appears and they keep or change their mind, saying whether it was the evidence or the score.
    - Overrides only show recruiters who disagree with the score. This shows those who follow it. The page is never sent the score, rank or candidate id early, and nothing here selects or rejects anyone.
    - Scores within 2 points of the cut-off are "too close to call": GlassBox gives no recommendation and leaves them out of the totals. The Override Auditor follows the same rule: those decisions are recorded, but never tested as overrides.
    - For every recorded decision, the server looks up the recommendation, rank, group and reveal state itself. The browser sends only the choice and the reason. If someone decides on the same person again, only the latest decision is tested, and a selection that is undone is not tested at all. All of them stay in the log.
    - Limit: someone who studied the ranking first may recognise an applicant from the evidence.
11. **Hidden Text Is Never Credited** (`resume_files.py`):
    - Resumes (PDF or Word) are read the way a person sees them. White, transparent, tiny, covered or off-page text is kept apart, earns nothing, and the recruiter and the applicant are both told how many words were hidden. It is a reason to look, not an accusation: templates can contain it.
    - Limit: text hidden under a photograph, or white text over a dark picture that a scan covers, may not be caught.
12. **Applicants Keep Control** (`repositories/erasure.py`):
    - Before applying, they are told what software does and what a person does. From their private link they can replace a wrong resume, ask for a human review, or erase everything held about them.
    - Erasing also removes the text from the SQLite file. A Postgres provider may keep recovery history a little longer (up to 6 hours on Neon's free plan, December 2026), and the applicant is told. What stays, under the application number only: a recruiter's decision with its reason, and the ledger's step names and hashes. The erasure is a ledger entry, so history deleted any other way still shows.
13. **A Log You Can Check Without Us** (`frontend/src/checkLog.js`):
    - The whole audit log can be saved as a file. The public `/check-log` page recalculates every seal in the reader's own browser, with nothing sent to the server.
    - Limit: a log rebuilt from scratch passes unless it is compared with a hash saved earlier, such as the one printed in each audit report. The page says so.
14. **Worth a Second Look** (`SecondLook.jsx`):
    - People who ranked low but scored 90% or more on the test, at least 30 points above their resume score, are pointed out above the ranking. No score or rank changes.
15. **No Invented Data**:
    - A resume is checked for the skills the job itself lists, as well as the common ones. "SQL" is never taken as proof of MySQL, or C++ as proof of C.
    - Applicants are told which required skills were not found, and can correct their resume before a decision is made.
    - The test has questions for 14 common software and data skills. If a job asks for anything else, recruiters are told which of its skills the test does not cover.
    - Limit: this finds that a skill is named, not that the sentence is true. "No experience with PyTorch" still names PyTorch, so read the evidence.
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

## 3. The Two-Minute Demo

1. **Landing page**: scroll from "Rejected" to the reason. Let someone else play "You decide" before you explain it.
2. **HR workspace**: choose **Recruiter** and press **Start the tour** at the bottom. It walks through the rest, and each step is ticked by doing it:
   - judge an applicant before seeing the score
   - open the top applicant, read the lines behind the score, then reveal who they are
   - reject them anyway, and write down why
   - find that decision in the audit log
3. **Catch a trick**: open a job's application link, choose **Try one with hidden keywords**, and send it. GlassBox reports the hidden words and gives no credit for them.
4. **Finish on Accountability**: the log check, the impact ratios, and an honest list of what hiring rules ask for and what GlassBox does not cover.

Optional: edit a row of `candidate_timeline` with any SQLite tool, press **Check again**, and the changed event is named.

To start fresh, sign in as **Admin** and press **Load Demo** (on a server with permanent data, run `python manage_users.py reload-demo` instead). It loads 32 invented applicants: 20 for the backend job and 12 for the machine learning job.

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

**Not ready for real candidate data yet.** Once an account exists, the HR workspace requires signing in and every endpoint checks the person's role (`access.py`). Candidates need no account: applying gives them a private link, and only that link opens their application or acts on it. The database stores its hash, not the link, and a recruiter can replace a lost one from the candidate inspector, which is recorded in the timeline. Before the first account exists, someone on the local machine can still open demo candidates without a link. Requests are limited per account, or per network address for anyone not signed in: 300 a minute overall, 40 AI or bulk requests per 10 minutes, and 60 applications an hour (`limits.py`). On SQLite, counts are kept in one server process, so run a single worker. On Postgres, the AI and application limits are counted in the database and shared by every copy of the server. If a reverse proxy sits on another machine, start uvicorn with `--forwarded-allow-ips` set to the proxy's address, or everyone will share one limit. Serve over HTTPS before deploying.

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
pip install -r tests/requirements.txt      # once; includes the language model's libraries
python tests/run_all.py                    # everything, plus the ranking snapshots
python tests/run_all.py postgresql://...   # the same on a spare Postgres server
python tests/test_accountability.py        # one suite
```
GitHub runs the same command on every push (`.github/workflows/tests.yml`).

### Prerequisites
- **Python**: Version 3.10 or 3.11
- **Node.js**: Version 18 or higher (with npm)
- **API Accounts**: Google AI Studio Account (for Gemini Generative API key)

### Public demo
Set `GLASSBOX_PUBLIC_DEMO=on` on a server that holds only invented data. Visitors then choose a role instead of typing a password, and the sample data loads by itself whenever the server starts empty (`demo_mode.py`). All visitors share one workspace. The scoring formula cannot be changed there, and the setting is ignored once a real account exists. Our own demo server, listed in `DEMO_HOSTS`, has it on by default; set it to `off` there to stop it.

On Vercel the site reaches the API through its own `/api` address, which `frontend/vercel.json` forwards to the server, a second Vercel project named `glassbox-api` with a Neon Postgres database, both in Singapore. Deploy the server from `CoC/` with `vercel deploy --prod`; pushing to GitHub updates only the website. Change the address there if the server moves. The sign-in cookie needs this, because browsers drop it when the page and the API are on different sites. All visitors then reach the server through Vercel, so people who are not signed in share one request limit.

### Keeping data on a host that wipes its disk
Set `DATABASE_URL` to a Postgres address (version 14 or newer) and restart. GlassBox creates its tables on first start; data in a SQLite file is not copied over. Remove the setting to go back to SQLite. `postgres.py` translates between the two, so the tables and queries are written once, and GitHub runs the tests on both. Pick a database in the same region as the server: the ranking page makes about 30 database calls.

In a public demo with permanent data, visitors cannot clear the workspace, and applications they add are erased after a week, at the next restart. To start again with only the sample data, run `python manage_users.py reload-demo` with the same `DATABASE_URL`.

### Environment Variables & Settings
The application relies on a `.env` file at the backend root directory (`CoC/`) to read configurations:
- `GEMINI_API_KEY`: Google Gemini API credentials (obtained from [Google AI Studio](https://aistudio.google.com/)).
- `GEMINI_MODEL`: Specifies which Google Gemini model to query (defaults to `gemini-1.5-flash`). Supported models include `gemini-1.5-flash`, `gemini-1.5-pro`, and `gemini-3.6-flash`.
- `DATABASE_URL`: Where data is kept. A SQLite file by default (`sqlite:///clearhire.db`), or a Postgres server (`postgresql://...`), described below.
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
