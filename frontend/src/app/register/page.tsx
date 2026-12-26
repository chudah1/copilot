"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { AuthShell } from "@/components/auth/auth-shell";
import { FollowPreview } from "@/components/auth/follow-preview";
import { followPreview } from "@/lib/following";
import { ideaSavePreview } from "@/lib/research-ideas";
import { Button } from "@/components/ui/button";
import { GoogleSignIn } from "@/components/auth/google-sign-in";
import { getErrorMessage } from "@/lib/errors";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { safeAuthRedirect } from "@/lib/auth-redirect";
import { WaitlistForm } from "@/app/_mkt/waitlist-form";

function RegisterPageInner() {
  const { register, isLoading } = useAuth();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const next = searchParams.get("next");
  const redirectTo = next ? safeAuthRedirect(next, "/research") : null;
  const follow = isLoading ? null : followPreview(redirectTo);
  const idea = isLoading ? null : ideaSavePreview(redirectTo);

  const passwordOk = password.length >= 8;

  if (!REGISTRATION_OPEN) {
    return (
      <AuthShell

        title="Join the waitlist."
        description="PenKeep is in private beta. Leave your email and we'll send you access."
        footer={(
          <p className="text-sm text-muted-foreground text-center">
            Already have an account?{" "}
            <Link href={redirectTo ? `/login?next=${encodeURIComponent(redirectTo)}` : "/login"} className="underline underline-offset-2 hover:text-foreground transition-colors">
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

      title={idea ? "Save your research" : follow?.questions ? `Follow ${follow.ticker}` : "Create your account"}
      description={idea?.configure ? `We’ll save “${idea.title}”. Next, you’ll choose which figures to follow.`
        : idea ? `We’ll save “${idea.title}” in Research. You can come back to it any time.`
        : follow ? undefined : "Save companies and see what changes in their filings. No portfolio needed."}
      context={follow && <FollowPreview follow={follow} />}
      footer={(
        <p className="text-sm text-muted-foreground text-center">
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
        <form onSubmit={handleSubmit} className="space-y-5">
          <div className="space-y-1.5">
            <label htmlFor="email" className="text-sm font-medium block">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              className="auth-input"
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="password" className="text-sm font-medium block">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              className="auth-input"
            />
            {password.length > 0 && (
              <p className={`text-sm transition-colors ${passwordOk ? "text-emerald-600" : "text-muted-foreground/60"}`}>
                {passwordOk ? "✓ 8+ characters" : `${password.length}/8 characters`}
              </p>
            )}
          </div>

          {error && (
            <p className="font-sans text-sm text-destructive" role="alert">
              {error}
            </p>
          )}

          <Button type="submit" className="h-12 w-full" loading={loading} disabled={password.length > 0 && !passwordOk}>
            <span className="text-sm font-medium">{idea ? "Create account and save idea" : follow?.questions ? `Create account and follow ${follow.ticker}` : "Create account"}</span>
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
