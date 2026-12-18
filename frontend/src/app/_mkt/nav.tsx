"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, X } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { mk } from "./tokens";
import { PenKeepMark } from "./mark";

interface MarketingNavProps {
  active?: "faq" | "blog" | "security" | "pricing";
}

const links = [
  { href: "/research", label: "Research" },
  { href: "/stories", label: "Stories" },
  { href: "/time-machine", label: "Time Machine" },
  { href: "/pricing", label: "Pricing" },
  { href: "/faq", label: "FAQ" },
  { href: "/security", label: "Security" },
];

export function MarketingNav({ active }: MarketingNavProps) {
  const { isAuthenticated, isLoading } = useAuth();
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const signedIn = !isLoading && isAuthenticated;
  const navLinks = (mobile = false) => links.filter(({ href }) => mobile || !["/faq", "/security"].includes(href)).map(({ href, label }) => (
    <Link key={href} href={href} onClick={() => setMobileOpen(false)}
      aria-current={pathname === href || pathname.startsWith(href + "/") || (active && href === "/" + active) ? "page" : undefined}
      className="py-3 text-[#474b42] hover:text-[#174e37] hover:underline aria-[current=page]:underline underline-offset-4">{label}</Link>
  ));

  return (
    <nav aria-label="Main" style={{ fontFamily: mk.sans }}
      onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setMobileOpen(false); }}
      onKeyDown={e => { if (mobileOpen && e.key === "Escape") { setMobileOpen(false); trigger.current?.focus(); } }}
      className="sticky top-0 z-50 border-b border-[#233b261f] bg-[#fffefaf5] text-[#182d20] backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-[1540px] items-center justify-between gap-3 px-4 text-sm sm:h-[72px] sm:px-[4.5%]">
        <Link href="/" className="flex items-center gap-2" onClick={() => setMobileOpen(false)}>
          <PenKeepMark size={24} color={mk.accentDeep} />
          <span className="wordmark sm:text-[32px]">penKeep</span>
        </Link>
        <div className="hidden items-center gap-[2.2vw] lg:flex">{navLinks()}</div>
        <div className="flex items-center gap-3 sm:gap-6">
          {!signedIn && <Link href="/login" className="py-3 hover:underline underline-offset-4">Sign in</Link>}
          <Link href={signedIn ? "/dashboard" : "/register"} onClick={() => setMobileOpen(false)}
            className="hidden min-h-10 items-center gap-2 rounded-md bg-[#174e37] px-5 font-medium text-white hover:bg-[#0d3827] sm:inline-flex">
            {signedIn ? "Go to app" : REGISTRATION_OPEN ? "Create account" : "Join waitlist"}
          </Link>
          {signedIn && <Link className="sm:hidden" href="/dashboard">Go to app</Link>}
          <button ref={trigger} type="button" className="flex size-11 items-center justify-center lg:hidden"
            onClick={() => setMobileOpen(v => !v)} aria-expanded={mobileOpen} aria-controls="marketing-menu"
            aria-label={mobileOpen ? "Close menu" : "Open menu"}>
            {mobileOpen ? <X size={22} /> : <Menu size={22} />}
          </button>
        </div>
      </div>
      {mobileOpen && <div id="marketing-menu" className="absolute inset-x-0 top-full flex max-h-[80dvh] flex-col divide-y divide-[#dedbcf] overflow-auto border-y border-[#dedbcf] bg-[#fffefa] px-6 py-3 shadow-md lg:hidden">
        {navLinks(true)}
        {!signedIn && <Link href="/register" className="py-3 font-medium text-[#174e37] sm:hidden">{REGISTRATION_OPEN ? "Create account" : "Join waitlist"}</Link>}
      </div>}
    </nav>
  );
}
