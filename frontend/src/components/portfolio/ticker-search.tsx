"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { searchCompanies } from "@/lib/company-search";
import { isResearchQuestion, rankMatches, type TickerResult } from "@/lib/ticker-matches";

interface TickerSearchProps {
  value: string;
  onSelect: (ticker: string, name: string) => void;
  onChange?: (value: string) => void;
  placeholder?: string;
  autoFocus?: boolean;
  research?: boolean;
}

interface MenuPosition {
  top?: number;
  bottom?: number;
  left: number;
  width: number;
  maxHeight: number;
}

export function TickerSearch({ value, onSelect, onChange, autoFocus, research = false, placeholder = "NVDA or Nvidia" }: TickerSearchProps) {
  const [results, setResults] = useState<TickerResult[]>([]);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const active = useRef<AbortController | null>(null);
  const [menuPosition, setMenuPosition] = useState<MenuPosition | null>(null);

  const updateMenuPosition = useCallback(() => {
    const inputBounds = containerRef.current?.getBoundingClientRect();
    if (!inputBounds) return;

    const below = window.innerHeight - inputBounds.bottom - 16;
    const above = inputBounds.top - 16;
    const flip = below < 180 && above > below;
    setMenuPosition({
      ...(flip
        ? { bottom: window.innerHeight - inputBounds.top + 8 }
        : { top: inputBounds.bottom + 8 }),
      left: inputBounds.left,
      width: inputBounds.width,
      maxHeight: Math.max(96, flip ? above : below),
    });
  }, []);

  const cancel = useCallback(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    active.current?.abort();
  }, []);

  const search = (q: string) => {
    cancel();
    setOpen(false);
    setResults([]);
    setActiveIndex(-1);
    if (!q.trim() || q.length > 100 || (research && isResearchQuestion(q))) return;
    debounceRef.current = setTimeout(async () => {
      const request = new AbortController();
      active.current = request;
      try {
        const ranked = research
          ? (await searchCompanies(q, request.signal)).matches
          : rankMatches(q, await api.get<TickerResult[]>(`/api/portfolio/search?q=${encodeURIComponent(q)}`));
        if (request.signal.aborted) return;
        setResults(ranked);
        setOpen(ranked.length > 0);
      } catch {
        if (request.signal.aborted) return;
        setResults([]);
        setOpen(false);
      }
    }, 300);
  };

  useEffect(() => cancel, [cancel]);

  useEffect(() => {
    if (!open) {
      return;
    }

    updateMenuPosition();
    window.addEventListener("resize", updateMenuPosition);
    // Follow the input when its parent scrolls inside the dashboard.
    window.addEventListener("scroll", updateMenuPosition, true);
    return () => {
      window.removeEventListener("resize", updateMenuPosition);
      window.removeEventListener("scroll", updateMenuPosition, true);
    };
  }, [open, updateMenuPosition]);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      const target = e.target as Node;
      if (
        containerRef.current &&
        !containerRef.current.contains(target) &&
        !menuRef.current?.contains(target)
      ) {
        cancel();
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [cancel]);

  const select = (result: TickerResult) => {
    cancel();
    onChange?.(result.ticker);
    setOpen(false);
    onSelect(result.ticker, result.name);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") {
      cancel();
      setOpen(false);
      return;
    }
    if (!open || results.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex(i => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex(i => Math.max(i - 1, 0));
    } else if (e.key === "Enter" && activeIndex >= 0) {
      e.preventDefault();
      select(results[activeIndex]);
    }
  };

  return (
    <div ref={containerRef} className="relative w-full">
      <Input
        autoFocus={autoFocus}
        aria-label="Company name or ticker"
        placeholder={placeholder}
        value={value}
        onChange={(e) => {
          const nextQuery = e.target.value.toUpperCase();
          onChange?.(nextQuery);
          search(nextQuery);
        }}
        onKeyDown={handleKeyDown}
        className="h-11 text-base"
        autoComplete="off"
        spellCheck={false}
      />
      {open && menuPosition && typeof document !== "undefined" && createPortal(
        <div
          ref={menuRef}
          className="fixed z-[100] overflow-hidden rounded-md border bg-card shadow-[0_20px_50px_rgba(33,24,17,0.12)]"
          style={{
            top: menuPosition.top,
            bottom: menuPosition.bottom,
            left: menuPosition.left,
            width: menuPosition.width,
            maxHeight: menuPosition.maxHeight,
          }}
        >
          <div className="border-b border-border/60 px-4 py-2">
            <p className="ui-label text-muted-foreground">
              Top matches
            </p>
          </div>
          <div
            className="overflow-y-auto"
            style={{ maxHeight: Math.max(96, menuPosition.maxHeight - 44) }}
          >
            {results.map((result, i) => (
              <button
                key={result.ticker}
                type="button"
                className={`grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left text-sm transition-colors hover:bg-muted ${i === activeIndex ? "bg-muted" : ""}`}
                onMouseDown={(e) => { e.preventDefault(); select(result); }}
                onMouseEnter={() => setActiveIndex(i)}
              >
                <span className="font-semibold ui-label text-foreground">
                  {result.ticker}
                </span>
                <span className="min-w-0 truncate text-sm text-muted-foreground">
                  {result.name}
                </span>
                {result.exchange ? (
                  <span className="shrink-0 text-xs text-muted-foreground/60">
                    {result.exchange}
                  </span>
                ) : (
                  <span />
                )}
              </button>
            ))}
          </div>
        </div>,
        document.body,
      )}
    </div>
  );
}
