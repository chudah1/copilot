import type { Metadata } from "next";
import { Cormorant, JetBrains_Mono, Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { UsageChoice } from "@/components/usage-choice";
import { Toaster } from "sonner";

const siteTitle = "penKeep · Understand the companies you invest in";
const siteDescription =
  "See how a business makes money, follow its results and check whether your reasons for investing still hold.";

const cormorant = Cormorant({
  subsets: ["latin"],
  style: ["normal", "italic"],
  variable: "--font-cormorant",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-jetbrains",
  display: "swap",
});

const geist = Geist({
  subsets: ["latin"],
  variable: "--font-geist",
  display: "swap",
});

const geistMono = Geist_Mono({
  subsets: ["latin"],
  variable: "--font-geist-mono",
  display: "swap",
});

export const metadata: Metadata = {
  metadataBase: new URL("https://penkeep.io"),
  title: siteTitle,
  description: siteDescription,
  applicationName: "penKeep",
  openGraph: {
    type: "website",
    locale: "en_GB",
    url: "/",
    siteName: "penKeep",
    title: siteTitle,
    description: siteDescription,
  },
  twitter: {
    card: "summary_large_image",
    title: siteTitle,
    description: siteDescription,
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className={`${cormorant.variable} ${jetbrainsMono.variable} ${geist.variable} ${geistMono.variable} antialiased`}>
        <AuthProvider>{children}<UsageChoice /></AuthProvider>
        <Toaster position="top-center" closeButton visibleToasts={2} />
      </body>
    </html>
  );
}
