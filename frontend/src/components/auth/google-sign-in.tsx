"use client";

import Script from "next/script";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { getErrorMessage } from "@/lib/errors";

const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
type GoogleWindow = Window & { google?: { accounts: { id: {
  initialize(options: { client_id: string; nonce: string; callback: (result: { credential: string }) => void }): void;
  renderButton(element: HTMLElement, options: Record<string, string | number>): void;
} } } };

export function GoogleSignIn({ next }: { next: string | null }) {
  const { googleLogin } = useAuth();
  const mount = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  useEffect(() => {
    const identity = (window as GoogleWindow).google?.accounts.id;
    if (!clientId || !ready || !identity) return;
    let active = true;
    api.post<{ nonce: string }>("/api/auth/google/challenge").then(({ nonce }) => {
      if (!active || !mount.current) return;
      identity.initialize({
        client_id: clientId, nonce,
        callback: async ({ credential }) => {
          if (!active) return;
          setWorking(true);
          try { await googleLogin(credential, next); }
          catch (cause) {
            setError(getErrorMessage(cause, "Google sign-in failed. Try again or use email."));
            setWorking(false);
          }
        },
      });
      identity.renderButton(mount.current, { type: "standard", text: "continue_with", size: "large", width: Math.min(mount.current.clientWidth, 380) });
    }).catch(() => { if (active) setError("Google sign-in is unavailable. Use email below."); });
    return () => { active = false; };
  }, [ready, next, googleLogin]);
  if (!clientId) return null;
  return <div className="mb-4 space-y-2">
    <Script src="https://accounts.google.com/gsi/client" onReady={() => setReady(true)} onError={() => setError("Google couldn’t load. Use email below.")} />
    <div ref={mount} hidden={working} />
    {working && <p role="status" className="text-sm">Signing in…</p>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </div>;
}
