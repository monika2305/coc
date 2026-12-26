# GlassBox

[![Tests](https://github.com/monika2305/coc/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/monika2305/coc/actions/workflows/tests.yml)

**[Open the live demo](https://coc-orpin.vercel.app)**. No account needed: pick a role and look around. Every applicant is invented.

[![A blurred red word, Rejected, above the line: GlassBox shows why.](CoC/frontend/public/share.png)](https://coc-orpin.vercel.app)

Software often helps decide who gets an interview, and the person turned down rarely learns why. GlassBox ranks applicants without showing who they are, shows the evidence behind every score, and keeps a record of what people decide next.

![The recruiter's ranking, with names hidden and each score split into its three parts](docs/ranking.jpg)

## What it does

- **Ranks blind.** Names, contact details, college and career gaps stay hidden and never reach the score.
- **Uses a formula anyone can check.** 50% resume skills, 30% test, 20% experience. AI never sets the score.
- **Asks the recruiter first.** In Decide first, they judge an applicant before seeing the score, so you can tell who is following the software.
- **Checks the humans too.** Going against a recommendation needs a written reason, and the Override Auditor looks for differences between groups.
- **Answers the applicant.** They see how they were scored and what would change it. They can fix their resume, ask for a person, or erase their data.
- **Keeps a log you can check without us.** Changing a past event breaks its seal, and [anyone can test a saved log](https://coc-orpin.vercel.app/check-log) in their own browser.

## Try it in two minutes

1. Open the [demo](https://coc-orpin.vercel.app/hr). The free server sleeps when idle, so the first visit can take up to a minute.
2. Choose **Recruiter**, then **Start the tour**.
3. Open a job's application link, choose **Try one with hidden keywords**, and see what GlassBox says about the hidden words.

## Run it yourself

You need Python 3.10 or 3.11 and Node.js 18 or newer.

```bash
cd CoC
pip install -r requirements.txt
uvicorn api:app --port 8000
```

In a second terminal:

```bash
cd CoC/frontend
npm install
npm run dev
```

Open http://localhost:5173. A Gemini key is optional.

Built with FastAPI, SQLite, React and Tailwind. [The full guide](CoC/README.md) covers how each part works, accounts and roles, settings and tests.

## What it is not

- It is a prototype, and not ready for real applicants. The demo server loses its data whenever it restarts.
- Its fairness checks are signals for a person to look into. They do not prove or rule out discrimination, and they are not an independent audit.
- It finds that a resume names a skill, not that the claim is true.
- It never hires or rejects anyone. A person does.

Made by team ArchiTechs.
