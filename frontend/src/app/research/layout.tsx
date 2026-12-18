import { Navbar } from "@/components/layout/navbar";

export default function ResearchLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <Navbar />
      <main className="pb-24 md:pb-0">{children}</main>
    </>
  );
}
