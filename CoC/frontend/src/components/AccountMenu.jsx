import { useEffect, useRef, useState } from 'react';
import { LogIn, LogOut, UserCheck } from 'lucide-react';
import { API_BASE, apiFetch, getActorName, setActorName } from '../api';

const field = "mt-1 w-full px-3 py-2 rounded-lg border border-[#E4E7EC] bg-white text-sm text-[#172033]";
const control = "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-[#E4E7EC] bg-white hover:bg-[#F8FAFC] text-[#172033]";

/** Header control: who your actions are recorded under. */
export default function AccountMenu() {
  const [user, setUser] = useState(null);
  const [typedName, setTypedName] = useState(getActorName);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const dialog = useRef(null);

  // Checked again on focus, so an expired session does not still look signed in.
  useEffect(() => {
    const refresh = () => apiFetch(`${API_BASE}/auth/me`)
      .then((res) => (res.ok ? res.json() : null))
      .then((body) => body && setUser(body.user))
      .catch(() => {});
    refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);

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
      const body = await res.json();
      if (res.ok) {
        setUser(body.user);
        dialog.current.close();
      } else {
        setError(typeof body.detail === "string" ? body.detail : "Check your email and password.");
      }
    } catch {
      setError("GlassBox could not be reached. Check that the server is running.");
    } finally {
      setBusy(false);
    }
  };

  const signOut = async () => {
    try {
      const res = await apiFetch(`${API_BASE}/auth/sign-out`, { method: "POST" });
      if (res.ok) setUser(null);
    } catch {
      // Still signed in, and the header keeps saying so.
    }
  };

  if (user) {
    return (
      <div className="flex items-center gap-2 text-xs text-[#172033]">
        <span className="hidden sm:inline-flex items-center gap-1.5 font-medium" title={`${user.email}, ${user.role}`}>
          <UserCheck className="w-3.5 h-3.5 text-[#2E7D32]" aria-hidden="true" /> {user.name}
        </span>
        <button onClick={signOut} className={control}><LogOut className="w-3.5 h-3.5" aria-hidden="true" /> <span className="sr-only sm:not-sr-only">Sign out</span></button>
      </div>
    );
  }

  return (
    <>
      <input
        aria-label="Your name for the audit trail"
        title="Recorded as self-declared. Sign in to have your actions confirmed as yours."
        value={typedName}
        maxLength={80}
        placeholder="Your name"
        onChange={(e) => { setTypedName(e.target.value); setActorName(e.target.value); }}
        className="hidden md:block w-32 px-2 py-1.5 rounded-lg border border-[#E4E7EC] bg-white text-xs text-[#172033] placeholder:text-[#667085]"
      />
      <button onClick={() => { setError(""); dialog.current.showModal(); }} className={control}>
        <LogIn className="w-3.5 h-3.5" aria-hidden="true" /> <span className="sr-only sm:not-sr-only">Sign in</span>
      </button>
      <dialog ref={dialog} aria-labelledby="sign-in-title" onClose={(e) => e.currentTarget.querySelector("form").reset()}
        className="w-[min(24rem,calc(100vw-2rem))] rounded-xl p-6 text-[#172033] shadow-xl backdrop:bg-[#172033]/50">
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
            <button type="button" onClick={() => dialog.current.close()} className={control}>Cancel</button>
            <button disabled={busy} className="px-4 py-2 rounded-lg text-sm font-medium bg-[#4F46E5] hover:bg-[#4338CA] text-white disabled:opacity-60">
              {busy ? "Signing in" : "Sign in"}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
