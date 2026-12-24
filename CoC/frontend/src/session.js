import { useCallback, useEffect, useState } from 'react';
import { API_BASE, apiFetch, SIGNED_OUT } from './api';

/**
 * Who is signed in and what they may do. This only decides what to show; the
 * server checks every request itself (access.py).
 */
export function useSession() {
  const [session, setSession] = useState({ ready: false, user: null, required: false, permissions: [] });

  const refresh = useCallback(async () => {
    try {
      const res = await apiFetch(`${API_BASE}/auth/me`);
      if (!res.ok) throw new Error("Session check failed");
      const body = await res.json();
      setSession((prev) => {
        // Someone else's screen must not stay up: drop everything already loaded.
        if (prev.user && (prev.user.email !== body.user?.email || prev.user.role !== body.user?.role)) {
          window.location.reload();
        }
        return { ready: true, user: body.user, required: body.sign_in_required, permissions: body.permissions };
      });
    } catch {
      setSession((prev) => ({ ...prev, ready: true }));
    }
  }, []);

  useEffect(() => {
    refresh();
    window.addEventListener("focus", refresh);
    window.addEventListener(SIGNED_OUT, refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener(SIGNED_OUT, refresh);
    };
  }, [refresh]);

  return {
    ...session,
    locked: session.required && !session.user,
    // Before any account exists there are no roles, and everything is available.
    can: (permission) => !session.required || session.permissions.includes(permission),
  };
}
