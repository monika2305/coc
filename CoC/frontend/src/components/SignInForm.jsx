import { useState } from 'react';
import { Shield } from 'lucide-react';
import { API_BASE, apiFetch, refusal } from '../api';

const field = "mt-1 w-full px-3 py-2 rounded-lg border border-[#E4E7EC] bg-white text-sm text-[#172033]";

/** Reloads on success, so nothing from a previous person stays in memory. */
export default function SignInForm({ onCancel }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const signIn = async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    setBusy(true);
    setError("");
    try {
      const res = await apiFetch(`${API_BASE}/auth/sign-in`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(form))),
      });
      if (res.ok) return window.location.reload();
      const body = await res.json();
      setError(typeof body.detail === "string" ? body.detail : "Check your email and password.");
    } catch {
      setError("GlassBox could not be reached. Check that the server is running.");
    }
    setBusy(false);
  };

  return (
    <form onSubmit={signIn} className="space-y-4">
      <h2 id="sign-in-title" className="text-lg font-semibold">Sign in to GlassBox</h2>
      <label className="block text-sm font-medium">Email
        <input name="email" type="email" required maxLength={254} autoComplete="username" className={field} />
      </label>
      <label className="block text-sm font-medium">Password
        <input name="password" type="password" required maxLength={256} autoComplete="current-password" className={field} />
      </label>
      <p role="alert" className="text-sm text-[#A82835] empty:hidden">{error}</p>
      <div className="flex justify-end gap-2">
        {onCancel && (
          <button type="button" onClick={onCancel} className="px-4 py-2 rounded-lg text-sm font-medium border border-[#E4E7EC] hover:bg-[#F8FAFC]">Cancel</button>
        )}
        <button disabled={busy} className="px-4 py-2 rounded-lg text-sm font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white disabled:opacity-60">
          {busy ? "Signing in" : "Sign in"}
        </button>
      </div>
    </form>
  );
}

const DEMO_ROLES = [
  ["recruiter", "Recruiter", "Ranks candidates blind, reveals identities and records decisions."],
  ["reviewer", "Reviewer", "Answers candidates who ask for a human review. Cannot hire."],
  ["compliance", "Compliance", "Checks selection rates by group. Cannot see who a candidate is."],
  ["admin", "Admin", "Runs the workspace and reloads the sample data."],
];

function DemoRoles() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const enter = async (role) => {
    setBusy(true);
    setError("");
    try {
      const res = await apiFetch(`${API_BASE}/auth/demo`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role }),
      });
      if (res.ok) return window.location.reload();
      setError(await refusal(res, "That did not work. Try again."));
    } catch {
      setError("GlassBox could not be reached. Try again in a moment.");
    }
    setBusy(false);
  };

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Who are you today?</h2>
      <p className="text-sm text-[#667085]">Each role sees only what its job needs. You can switch at any time.</p>
      <ul className="space-y-2">
        {DEMO_ROLES.map(([role, name, does]) => (
          <li key={role}>
            <button disabled={busy} onClick={() => enter(role)}
              className="w-full text-left px-4 py-3 rounded-lg border border-[#E4E7EC] hover:border-[#4F46E5] hover:bg-[#F8FAFC] disabled:opacity-60">
              <span className="block text-sm font-semibold">{name}</span>
              <span className="block text-sm text-[#667085]">{does}</span>
            </button>
          </li>
        ))}
      </ul>
      <p role="alert" className="text-sm text-[#A82835] empty:hidden">{error}</p>
      <p className="text-xs text-[#667085]">This is a shared demo with invented candidates. Other visitors can see what you add, so keep real details out.</p>
    </div>
  );
}

/** Shown in place of the HR workspace when signing in is required. */
export function SignInPage({ onHome, demo }) {
  return (
    <main className="min-h-screen bg-[#F6F8FC] text-[#172033] flex flex-col items-center justify-center gap-6 p-4 font-sans">
      <div className="flex items-center gap-3">
        <Shield className="w-6 h-6 text-[#4F46E5]" aria-hidden="true" />
        <h1 className="text-xl font-extrabold tracking-wider font-mono">GLASSBOX</h1>
      </div>
      <div className="w-full max-w-sm bg-white border border-[#E4E7EC] rounded-xl p-6 shadow-sm">
        {demo ? <DemoRoles /> : <SignInForm />}
      </div>
      <button onClick={onHome} className="text-sm text-[#4F46E5] hover:underline">Back to the landing page</button>
    </main>
  );
}
