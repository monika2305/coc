import { useRef, useState } from 'react';
import { LogIn, LogOut, UserCheck } from 'lucide-react';
import { API_BASE, apiFetch, getActorName, setActorName } from '../api';
import SignInForm from './SignInForm';

const control = "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-line bg-panel hover:bg-hover text-ink";

/** Header control: who your actions are recorded under. */
export default function AccountMenu({ user, demo, notify }) {
  const [typedName, setTypedName] = useState(getActorName);
  const dialog = useRef(null);

  const signOut = async () => {
    try {
      const res = await apiFetch(`${API_BASE}/auth/sign-out`, { method: "POST" });
      if (res.ok) return window.location.reload();
    } catch { /* reported below */ }
    notify("You are still signed in: GlassBox could not be reached.", "error");
  };

  if (user) {
    return (
      <div className="flex items-center gap-2 text-xs text-ink">
        <span className="hidden sm:inline-flex items-center gap-1.5 font-medium" title={user.email}>
          <UserCheck className="w-3.5 h-3.5 text-good" aria-hidden="true" /> {user.name}
          <span className="font-normal text-mute">{user.role}</span>
        </span>
        <button onClick={signOut} className={control}>
          <LogOut className="w-3.5 h-3.5" aria-hidden="true" /> <span className="sr-only sm:not-sr-only">{demo ? "Switch role" : "Sign out"}</span>
        </button>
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
        className="hidden md:block w-32 px-2 py-1.5 rounded-lg border border-line bg-panel text-xs text-ink placeholder:text-mute"
      />
      <button onClick={() => dialog.current.showModal()} className={control}>
        <LogIn className="w-3.5 h-3.5" aria-hidden="true" /> <span className="sr-only sm:not-sr-only">Sign in</span>
      </button>
      <dialog ref={dialog} aria-labelledby="sign-in-title"
        className="w-[min(24rem,calc(100vw-2rem))] border border-line bg-panel p-6 text-ink shadow-xl backdrop:bg-black/70">
        <SignInForm onCancel={() => dialog.current.close()} />
      </dialog>
    </>
  );
}
