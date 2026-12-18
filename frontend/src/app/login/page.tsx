"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Eye, EyeOff } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { AuthShell } from "@/components/auth/auth-shell";
import { Button } from "@/components/ui/button";
import { GoogleSignIn } from "@/components/auth/google-sign-in";
import { getErrorMessage } from "@/lib/errors";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { safeAuthRedirect } from "@/lib/auth-redirect";

const inputCls = "w-full border border-border bg-background px-3 py-2 font-sans text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:border-foreground/30";

function LoginPageInner() {
  const { login } = useAuth();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [handoff, setHandoff] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const next = searchParams.get("next");
  const redirectTo = next ? safeAuthRedirect(next, "/dashboard") : null;
  const followTicker = redirectTo?.match(/^\/research\/([A-Z0-9._-]+)\?follow=/)?.[1];
  const destination = followTicker ? "Returning to research" : "Opening dashboard";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    setHandoff(false);
    try {
      await login(email, password, redirectTo);
      setHandoff(true);
    } catch (error: unknown) {
      setError(getErrorMessage(error, "Login failed"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell
      eyebrow="Sign In"
      title={followTicker ? `Follow ${followTicker}` : "Welcome back."}
      description={followTicker ? "Sign in to save this company. No shares needed." : "Pick up where you left off."}
      asideHeading="Inside"
      asideBody="What needs attention shows up first."
      asideItems={[
        {
          eyebrow: "Review",
          title: "What changed?",
          body: "Compare the latest filings with the figures you saved.",
        },
        {
          eyebrow: "History",
          title: "Why did you invest?",
          body: "Your reasons, reviews and notes stay with each position.",
        },
      ]}
      footer={(
        <p className="font-mono text-[10px] text-muted-foreground/70 text-center">
          No account?{" "}
          <Link
            href={redirectTo ? `/register?next=${encodeURIComponent(redirectTo)}` : "/register"}
            className="underline underline-offset-2 hover:text-foreground transition-colors"
          >
            {REGISTRATION_OPEN ? "Sign up" : "Join the waitlist"}
          </Link>
        </p>
      )}
    >
      <div className="w-full max-w-sm">
        <GoogleSignIn next={redirectTo} />
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="email" className="font-mono text-[10px] uppercase tracking-[0.15em] text-muted-foreground block">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              disabled={loading || handoff}
              className={inputCls}
            />
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="password" className="font-mono text-[10px] uppercase tracking-[0.15em] text-muted-foreground">
                Password
              </label>
              <Link
                href="/forgot-password"
                className="font-mono text-[10px] uppercase tracking-[0.12em] text-muted-foreground/60 hover:text-foreground transition-colors"
              >
                Forgot?
              </Link>
            </div>
            <div className="relative">
              <input
                id="password"
                autoComplete="current-password"
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                disabled={loading || handoff}
                className={`${inputCls} pr-10`}
              />
              <button
                type="button"
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((visible) => !visible)}
                disabled={loading || handoff}
                className="absolute right-2 top-1/2 -translate-y-1/2 p-1 text-muted-foreground/60 transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
              >
                {showPassword ? <EyeOff className="size-4" aria-hidden="true" /> : <Eye className="size-4" aria-hidden="true" />}
              </button>
            </div>
          </div>

          {error && (
            <p className="font-sans text-sm text-destructive" role="alert">
              {error}
            </p>
          )}

          {(loading || handoff) && !error && (
            <div
              className="border border-border/70 bg-background/55 px-3 py-2.5"
              role="status"
              aria-live="polite"
            >
              <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-primary">
                {handoff ? destination : "Signing you in"}
              </p>
              <p className="mt-1 font-sans text-sm leading-relaxed text-foreground/72">
                {handoff
                  ? followTicker ? `Opening your ${followTicker} report.` : "Your session is live. Bringing your portfolio and decision inbox into view now."
                  : "Checking your email and password. This usually only takes a moment."}
              </p>
            </div>
          )}

          <Button type="submit" className="w-full" loading={loading || handoff}>
            <span className="font-mono text-[11px] uppercase tracking-[0.15em]">
              {handoff ? destination : loading ? "Signing in" : "Sign in"}
            </span>
          </Button>
        </form>
      </div>
    </AuthShell>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginPageInner />
    </Suspense>
  );
}
