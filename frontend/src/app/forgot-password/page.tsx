"use client";

import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { AuthShell } from "@/components/auth/auth-shell";
import { Button } from "@/components/ui/button";
import { getErrorMessage } from "@/lib/errors";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      await api.post("/api/auth/forgot-password", { email });
      setSent(true);
    } catch (err: unknown) {
      setError(getErrorMessage(err, "Something went wrong"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell

      title={sent ? "Check your inbox." : "Reset your password."}
      description={sent
        ? "If the address exists, the reset link is already on its way."
        : "Enter your email and we'll send a reset link if the account exists."}
      footer={(
        <p className="text-sm text-muted-foreground text-center">
          <Link href="/login" className="underline underline-offset-2 hover:text-foreground transition-colors">
            Back to sign in
          </Link>
        </p>
      )}
    >
      <div className="max-w-sm">
        {sent ? (
          <div className="space-y-5">
            <p className="font-sans text-sm text-muted-foreground leading-relaxed">
              If <span className="text-foreground">{email}</span> has an account, a reset link is on its way.
            </p>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="email" className="text-sm font-medium block">
                Email
              </label>
              <input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoFocus
                className="auth-input"
              />
            </div>

            {error && (
              <p className="font-sans text-sm text-destructive" role="alert">{error}</p>
            )}

            <Button type="submit" className="h-12 w-full" loading={loading}>
              <span className="text-sm font-medium">Send reset link</span>
            </Button>
          </form>
        )}
      </div>
    </AuthShell>
  );
}
