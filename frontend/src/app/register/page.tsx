"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { AuthShell } from "@/components/auth/auth-shell";
import { Button } from "@/components/ui/button";
import { GoogleSignIn } from "@/components/auth/google-sign-in";
import { getErrorMessage } from "@/lib/errors";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { safeAuthRedirect } from "@/lib/auth-redirect";
import { WaitlistForm } from "@/app/_mkt/waitlist-form";

const inputCls = "w-full border border-border bg-background px-3 py-2 font-sans text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:border-foreground/30";

function RegisterPageInner() {
  const { register } = useAuth();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const next = searchParams.get("next");
  const redirectTo = next ? safeAuthRedirect(next, "/research") : null;
  const followTicker = redirectTo?.match(/^\/research\/([A-Z0-9._-]+)\?follow=/)?.[1];

  const passwordOk = password.length >= 8;

  if (!REGISTRATION_OPEN) {
    return (
      <AuthShell
        eyebrow="Private Beta"
        title="Join the waitlist."
        description="PenKeep is in private beta. Leave your email and we'll send you access."
        asideHeading="What's coming"
        asideBody="A few names, a written reason for each, and checks that tell you when that reason breaks."
        asideItems={[
          {
            eyebrow: "First step",
            title: "Add a few names.",
            body: "You do not need a full import to feel the product.",
          },
          {
            eyebrow: "Outcome",
            title: "Make the case explicit.",
            body: "Write what must stay true and what would break it.",
          },
        ]}
        footer={(
          <p className="font-mono text-[10px] text-muted-foreground/70 text-center">
            Already have an account?{" "}
            <Link href="/login" className="underline underline-offset-2 hover:text-foreground transition-colors">
              Sign in
            </Link>
          </p>
        )}
      >
        <div className="max-w-sm">
          <WaitlistForm />
        </div>
      </AuthShell>
    );
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (!passwordOk) {
      setError("Password must be at least 8 characters");
      return;
    }
    setLoading(true);
    try {
      await register(email, password, redirectTo);
    } catch (error: unknown) {
      setError(getErrorMessage(error, "Registration failed"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell
      eyebrow="Create Account"
      title={followTicker ? `Follow ${followTicker}` : "Create your account."}
      description="Save companies and see what changes in their filings. No portfolio needed."
      asideHeading="Following"
      asideBody="Keep your research in one place."
      asideItems={[
        {
          eyebrow: "First step",
          title: "Follow a company.",
          body: "Pick the figures you care about or start with the main results.",
        },
        {
          eyebrow: "Outcome",
          title: "Compare the next report.",
          body: "See the previous figure, the latest one and the filings behind both.",
        },
      ]}
      footer={(
        <p className="font-mono text-[10px] text-muted-foreground/70 text-center">
          Already have an account?{" "}
          <Link
            href={redirectTo ? `/login?next=${encodeURIComponent(redirectTo)}` : "/login"}
            className="underline underline-offset-2 hover:text-foreground transition-colors"
          >
            Sign in
          </Link>
        </p>
      )}
    >
      <div className="w-full max-w-sm">
        <GoogleSignIn next={redirectTo ?? "/research"} />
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
              className={inputCls}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="password" className="font-mono text-[10px] uppercase tracking-[0.15em] text-muted-foreground block">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              className={inputCls}
            />
            {password.length > 0 && (
              <p className={`font-mono text-[10px] tracking-[0.1em] transition-colors ${passwordOk ? "text-emerald-600" : "text-muted-foreground/60"}`}>
                {passwordOk ? "✓ 8+ characters" : `${password.length}/8 characters`}
              </p>
            )}
          </div>

          {error && (
            <p className="font-sans text-sm text-destructive" role="alert">
              {error}
            </p>
          )}

          <Button type="submit" className="w-full" loading={loading} disabled={password.length > 0 && !passwordOk}>
            <span className="font-mono text-[11px] uppercase tracking-[0.15em]">Create account</span>
          </Button>
        </form>
      </div>
    </AuthShell>
  );
}

export default function RegisterPage() {
  return (
    <Suspense fallback={null}>
      <RegisterPageInner />
    </Suspense>
  );
}
