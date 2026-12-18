"use client";

import { useEffect, useState } from "react";

export function FoundingForm() {
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [error, setError] = useState("");
  const [seats, setSeats] = useState<{ remaining: number; total: number } | null>(null);
  // Server decides whether we take money ("charge") or just capture intent
  // ("reserve"). Defaults to the safe reserve flow until the seats call says
  // otherwise, so no charge UI ever flashes before we know.
  const [mode, setMode] = useState<"reserve" | "charge">("reserve");

  useEffect(() => {
    fetch("/api/presale/seats")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        setSeats({ remaining: d.remaining, total: d.total });
        if (d.mode === "charge") setMode("charge");
      })
      .catch(() => {});
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setStatus("loading");
    setError("");
    try {
      const endpoint = mode === "charge" ? "/api/presale/checkout" : "/api/presale/reserve";
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: email.trim(), tier: "annual" }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || data.error || "Something went wrong.");
      }
      if (mode === "charge") {
        if (!data.checkout_url) throw new Error("Could not start checkout.");
        window.location.href = data.checkout_url;
        return;
      }
      setStatus("done");
    } catch (err) {
      setStatus("error");
      setError(err instanceof Error ? err.message : "Something went wrong.");
    }
  }

  const soldOut = seats != null && seats.remaining <= 0;

  if (status === "done") {
    return (
      <div role="status" className="space-y-2 border-t pt-5">
        <p className="font-semibold">Your founding membership is reserved.</p>
        <p className="text-sm text-muted-foreground">No payment was taken. We’ll email you before launch to complete your membership.</p>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="space-y-3">
      <label className="block text-sm font-medium">
        Email address
        <input type="email" autoComplete="email" required value={email} disabled={soldOut}
          onChange={(e) => setEmail(e.target.value)} className="auth-input mt-2" />
      </label>
      <button type="submit" disabled={status === "loading" || soldOut}
        className="min-h-12 w-full rounded-md bg-primary px-3 font-medium text-white hover:bg-primary/90 disabled:opacity-60">
        {soldOut ? "Sold out" : status === "loading"
          ? (mode === "charge" ? "Opening checkout…" : "Reserving…")
          : (mode === "charge" ? "Continue to checkout" : "Reserve my seat")}
      </button>
      {status === "error" && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="space-y-2 text-[13px] leading-relaxed text-muted-foreground">
        <p>{mode === "charge" ? "Stripe checkout. Refundable until launch." : "No payment now. Your founding rate stays the same while you’re a member."}</p>
        {seats && !soldOut && <p>{seats.remaining} of {seats.total} founding seats left</p>}
        <p>By reserving a seat you agree to our <a className="text-primary underline" href="/refunds">refund policy</a>.</p>
      </div>
    </form>
  );
}
