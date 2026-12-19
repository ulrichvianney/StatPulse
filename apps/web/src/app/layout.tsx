import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "StatPulse",
  description: "Analyse statistique de football",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="fr">
      <body className="min-h-dvh bg-background font-sans text-md text-foreground antialiased">{children}</body>
    </html>
  );
}
