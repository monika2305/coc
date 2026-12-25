import { useRef, useState } from 'react';
import { LogIn, LogOut, UserCheck } from 'lucide-react';
import { API_BASE, apiFetch, getActorName, setActorName } from '../api';
import SignInForm from './SignInForm';

const control = "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-[#E4E7EC] bg-white hover:bg-[#F8FAFC] text-[#172033]";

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
      <div className="flex items-center gap-2 text-xs text-[#172033]">
        <span className="hidden sm:inline-flex items-center gap-1.5 font-medium" title={user.email}>
          <UserCheck className="w-3.5 h-3.5 text-[#2E7D32]" aria-hidden="true" /> {user.name}
          <span className="font-normal text-[#667085]">{user.role}</span>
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
        className="hidden md:block w-32 px-2 py-1.5 rounded-lg border border-[#E4E7EC] bg-white text-xs text-[#172033] placeholder:text-[#667085]"
      />
      <button onClick={() => dialog.current.showModal()} className={control}>
        <LogIn className="w-3.5 h-3.5" aria-hidden="true" /> <span className="sr-only sm:not-sr-only">Sign in</span>
      </button>
      <dialog ref={dialog} aria-labelledby="sign-in-title"
        className="w-[min(24rem,calc(100vw-2rem))] rounded-xl p-6 text-[#172033] shadow-xl backdrop:bg-[#172033]/50">
        <SignInForm onCancel={() => dialog.current.close()} />
      </dialog>
    </>
  );
}
