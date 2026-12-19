import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "StatPulse",
  description: "Analyse statistique de football",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
