import type { Metadata } from "next";
import { Inter, Space_Grotesk } from "next/font/google";
import "../globals.css";
import { AdminShell } from "@/components/admin/shell";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const spaceGrotesk = Space_Grotesk({ subsets: ["latin"], variable: "--font-space-grotesk", weight: ["600", "700"], display: "swap" });

// Back-office : jamais indexé (balise + en-tête X-Robots-Tag de next.config + robots.txt).
export const metadata: Metadata = {
  title: "StatPulse · admin",
  robots: { index: false, follow: false, nocache: true, googleBot: { index: false, follow: false } },
  referrer: "no-referrer",
};

export default function AdminLayout({ children }: LayoutProps<"/admin">) {
  return (
    <html lang="fr" className={`${inter.variable} ${spaceGrotesk.variable}`}>
      <body className="min-h-dvh bg-background font-body text-base text-foreground antialiased">
        <AdminShell>{children}</AdminShell>
      </body>
    </html>
  );
}
