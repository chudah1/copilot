import { Navbar } from "@/components/layout/navbar";

export default function ResearchLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <Navbar />
      <main className="pb-20 sm:pb-0">{children}</main>
    </>
  );
}
