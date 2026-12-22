import type { ReactNode } from "react";
import Link from "next/link";
import { PenKeepMark } from "@/app/_mkt/mark";

export function AuthShell({
  title, description, context, children, footer,
}: {
  title: string;
  description?: string;
  context?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <main className="grid min-h-dvh grid-rows-[auto_1fr] bg-card lg:grid-cols-2 lg:grid-rows-1">
      <div className="relative isolate flex items-start overflow-hidden p-6 sm:p-10 lg:bg-[#fcf6e8] lg:p-12">
        <Link href="/" className="wordmark flex items-center gap-2 text-primary" aria-label="penKeep home">
          <PenKeepMark size={26} /> penKeep
        </Link>
        <div aria-hidden="true" className="absolute inset-0 -z-10 hidden bg-[url('/harbour.webp')] bg-cover bg-left-bottom lg:block [mask-image:linear-gradient(transparent_8%,black_45%)]" />
      </div>
      <section className="flex items-start justify-center px-6 pt-8 pb-16 sm:px-10 lg:items-center lg:py-16">
        <div className="w-full max-w-sm space-y-8">
          <header>
            <h1 className="type-title text-3xl sm:text-4xl">{title}</h1>
            {description && <p className="mt-3 leading-relaxed text-muted-foreground">{description}</p>}
            {context}
          </header>
          {children}
          {footer}
          <p className="text-center text-sm text-muted-foreground">
            <Link href="/privacy" target="_blank" rel="noopener noreferrer" className="underline underline-offset-4 hover:text-primary">Privacy policy</Link>
          </p>
        </div>
      </section>
    </main>
  );
}
