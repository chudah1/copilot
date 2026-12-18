import type { ReactNode } from "react";
import Link from "next/link";
import { PenKeepMark } from "@/app/_mkt/mark";

interface AuthAsideItem {
  eyebrow: string;
  title: string;
  body: string;
}

export function AuthShell({
  eyebrow,
  title,
  description,
  children,
  footer,
  asideHeading,
  asideBody,
  asideItems,
}: {
  eyebrow: string;
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  asideHeading?: string;
  asideBody?: string;
  asideItems?: AuthAsideItem[];
}) {
  return (
    <div className="product-shell">
      <main className="product-main flex min-h-screen items-center px-4 py-10 sm:px-8">
        <div className={`mx-auto grid w-full max-w-[30rem] gap-10 ${asideItems ? "lg:max-w-5xl lg:grid-cols-[minmax(0,30rem)_1fr] lg:items-center lg:gap-24" : ""}`}>
          <section className="product-panel p-6 sm:p-10">
            <div className="space-y-6">
              <div className="space-y-4 border-b border-border/60 pb-5">
                <div className="flex items-start justify-between gap-4">
                  <Link href="/" className="flex items-center gap-2 wordmark text-primary">
                    <PenKeepMark size={22} /> penKeep
                  </Link>
                  <p className="mt-2 text-sm text-muted-foreground">
                    {eyebrow}
                  </p>
                </div>

                <div className="space-y-2">
                  <h1 className="type-title text-[2.2rem] leading-tight text-foreground sm:text-[2.6rem]">
                    {title}
                  </h1>
                  {description && (
                    <p className="max-w-lg font-sans text-sm leading-relaxed text-muted-foreground">
                      {description}
                    </p>
                  )}
                </div>
              </div>

              {children}

              {footer && <div className="border-t border-border/60 pt-4">{footer}</div>}
            </div>
          </section>

          {asideItems && <aside className="space-y-5 px-2 lg:px-0">
            <div>
              <p className="text-sm text-primary">
                {asideHeading}
              </p>
              <p className="mt-2 font-display text-4xl leading-tight tracking-tight text-foreground">
                {asideBody}
              </p>
            </div>

            {asideItems.map((item) => (
              <div key={item.title} className="border-t border-border pt-5">
                <p className="text-sm text-primary">
                  {item.eyebrow}
                </p>
                <p className="mt-2 font-sans font-medium text-base leading-snug text-foreground">
                  {item.title}
                </p>
                <p className="mt-2 font-sans text-sm leading-relaxed text-muted-foreground">
                  {item.body}
                </p>
              </div>
            ))}
          </aside>}
        </div>
      </main>
    </div>
  );
}
