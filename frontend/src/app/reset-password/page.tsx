"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api";
import { AuthShell } from "@/components/auth/auth-shell";
import { Button } from "@/components/ui/button";
import { getErrorMessage } from "@/lib/errors";

function ResetPasswordInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const token = searchParams.get("token") ?? "";

  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const passwordOk = password.length >= 8;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (!passwordOk) {
      setError("Password must be at least 8 characters");
      return;
    }
    if (!token) {
      setError("Invalid reset link — please request a new one.");
      return;
    }
    setLoading(true);
    try {
      await api.post("/api/auth/reset-password", { token, new_password: password });
      router.push("/login?reset=1");
    } catch (err: unknown) {
      setError(getErrorMessage(err, "Reset failed — the link may have expired."));
    } finally {
      setLoading(false);
    }
  };

  if (!token) {
    return (
      <AuthShell

        title="Invalid link."
        description="Request a new reset link."
        footer={(
          <p className="text-sm text-muted-foreground text-center">
            <Link href="/forgot-password" className="underline underline-offset-2 hover:text-foreground transition-colors">
              Request a new reset link
            </Link>
          </p>
        )}
      >
        <div className="max-w-sm space-y-5">
          <p className="font-sans text-sm text-muted-foreground leading-relaxed">
            Request another reset email and open the newest link instead.
          </p>
        </div>
      </AuthShell>
    );
  }

  return (
    <AuthShell

      title="Set a new password."
      description="You will sign in again after this."
    >
      <div className="max-w-sm">
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="password" className="text-sm font-medium block">
              New password
            </label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              autoFocus
              className="auth-input"
            />
            {password.length > 0 && (
              <p className={`text-sm transition-colors ${passwordOk ? "text-emerald-600" : "text-muted-foreground/60"}`}>
                {passwordOk ? "✓ 8+ characters" : `${password.length}/8 characters`}
              </p>
            )}
          </div>

          {error && (
            <p className="font-sans text-sm text-destructive" role="alert">{error}</p>
          )}

          <Button type="submit" className="h-12 w-full" loading={loading} disabled={password.length > 0 && !passwordOk}>
            <span className="text-sm font-medium">Set new password</span>
          </Button>
        </form>
      </div>
    </AuthShell>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <ResetPasswordInner />
    </Suspense>
  );
}
