import { useCallback, useEffect, useRef, useState } from 'react';
import { API_BASE, apiFetch, SIGNED_OUT } from './api';

const RETRIES = 20;

/**
 * Who is signed in and what they may do. This only decides what to show; the
 * server checks every request itself (access.py).
 */
export function useSession() {
  const [session, setSession] = useState({ ready: false, failed: false, demo: false, canClear: false, user: null, required: false, permissions: [] });

  const retry = useRef(0);

  const refresh = useCallback(async (attempt = 0) => {
    try {
      const res = await apiFetch(`${API_BASE}/auth/me`);
      if (!res.ok) throw new Error("Session check failed");
      const body = await res.json();
      setSession((prev) => {
        // Someone else's screen must not stay up: drop everything already loaded.
        if (prev.user && (prev.user.email !== body.user?.email || prev.user.role !== body.user?.role)) {
          window.location.reload();
        }
        return { ready: true, failed: false, demo: Boolean(body.demo), canClear: body.can_clear !== false, user: body.user, required: body.sign_in_required, permissions: body.permissions };
      });
    } catch {
      // A free host sleeps when idle and needs up to a minute to wake.
      if (attempt >= RETRIES) setSession((prev) => ({ ...prev, failed: true }));
      else retry.current = setTimeout(() => refresh(attempt + 1), 4000);
    }
  }, []);

  useEffect(() => {
    const check = () => {
      clearTimeout(retry.current);
      refresh();
    };
    check();
    window.addEventListener("focus", check);
    window.addEventListener(SIGNED_OUT, check);
    return () => {
      clearTimeout(retry.current);
      window.removeEventListener("focus", check);
      window.removeEventListener(SIGNED_OUT, check);
    };
  }, [refresh]);

  return {
    ...session,
    tryAgain: () => {
      setSession((prev) => ({ ...prev, failed: false }));
      refresh();
    },
    locked: session.required && !session.user,
    // Before any account exists there are no roles, and everything is available.
    can: (permission) => !session.required || session.permissions.includes(permission),
  };
}
