"use client";

import { useSyncExternalStore } from "react";
import { weeklyChallenge } from "@/lib/weekly-challenge";

const key = "penkeep:weekly-mystery";
let inMemory = "";

function snapshot() {
  const { edition } = weeklyChallenge(Date.now());
  let completed;
  try { completed = window.localStorage.getItem(key); } catch { /* Private browsing. */ }
  if (inMemory === edition) completed = edition;
  return edition + (completed === edition ? ":done" : "");
}

function subscribe(update: () => void) {
  let timer: number;
  function refresh() {
    clearTimeout(timer);
    const now = Date.now();
    timer = window.setTimeout(refresh, weeklyChallenge(now).next - now);
    update();
  }
  refresh();
  window.addEventListener("focus", refresh);
  window.addEventListener("storage", refresh);
  window.addEventListener(key, refresh);
  return () => {
    clearTimeout(timer);
    window.removeEventListener("focus", refresh);
    window.removeEventListener("storage", refresh);
    window.removeEventListener(key, refresh);
  };
}

export function completeWeeklyChallenge(id: string) {
  const current = weeklyChallenge(Date.now());
  if (id !== current.id) return;
  try { window.localStorage.setItem(key, current.edition); } catch { inMemory = current.edition; }
  window.dispatchEvent(new Event(key));
}

export function useWeeklyChallenge() {
  const state = useSyncExternalStore(subscribe, snapshot, () => "");
  if (!state) return null;
  const current = weeklyChallenge(Number(state.split(":")[0]));
  const nextDate = new Date(current.next).toLocaleDateString("en-GB", {
    weekday: "long", day: "numeric", month: "short", timeZone: "UTC",
  });
  return { ...current, done: state.endsWith(":done"), nextDate };
}
