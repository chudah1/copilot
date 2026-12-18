import { AuthGuard } from "@/components/layout/auth-guard";
import { Navbar } from "@/components/layout/navbar";

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <AuthGuard>
      <div className="product-shell">
        <Navbar />
        <main className="product-main pb-24 md:pb-0">{children}</main>
      </div>
    </AuthGuard>
  );
}
