// Briques d'affichage du site (rendu serveur, aucune logique cliente).
import type { ReactNode } from "react";

export function PageTitle({ title, lead }: { title: string; lead?: string }) {
  return (
    <div className="grid gap-3">
      <h1 className="font-display text-3xl font-bold text-foreground md:text-4xl">{title}</h1>
      {lead ? <p className="max-w-3xl text-lg text-soft">{lead}</p> : null}
    </div>
  );
}

export function Card({ title, children, className = "" }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`grid gap-3 rounded-card border border-border bg-surface p-5 ${className}`}>
      {title ? <h2 className="font-display text-xl font-semibold text-foreground">{title}</h2> : null}
      {children}
    </section>
  );
}

export function Stat({ label, value, note, testId }: { label: string; value: string; note?: string; testId?: string }) {
  return (
    <div className="grid gap-1 rounded-card border border-border bg-surface p-4" data-testid={testId}>
      <p className="text-base text-muted">{label}</p>
      <p className="font-display text-3xl font-bold text-foreground">{value}</p>
      {note ? <p className="text-sm text-faint">{note}</p> : null}
    </div>
  );
}

export function Notice({ children, tone = "warning" }: { children: ReactNode; tone?: "warning" | "info" }) {
  const color = tone === "warning" ? "border-warning text-warning" : "border-border text-soft";
  return <p className={`rounded-md border px-4 py-3 text-base ${color}`}>{children}</p>;
}

export function Unavailable({ text }: { text: string }) {
  return (
    <p role="status" className="rounded-md border border-border bg-surface px-4 py-3 text-base text-muted">
      {text}
    </p>
  );
}

export function Loading({ text }: { text: string }) {
  return (
    <p role="status" aria-live="polite" className="animate-pulse rounded-md border border-border bg-surface px-4 py-6 text-base text-muted">
      {text}
    </p>
  );
}

const WIDTHS = Array.from({ length: 101 }, (_, i) => `w-[${i}%]`);

/** Classe de largeur proportionnelle (0 à 100 %). */
export const widthClass = (p: number) => WIDTHS[Number.isFinite(p) ? Math.max(0, Math.min(100, Math.round(p * 100))) : 0];

/** Barre 1N2 en 3 segments (largeurs proportionnelles). */
export function ProbabilityBar({ home, draw, label }: { home: number; draw: number; away: number; label: string }) {
  return (
    <div role="img" aria-label={label} className="flex h-2 w-full gap-1 overflow-hidden rounded-bar">
      <span className={`h-full rounded-bar bg-home ${widthClass(home)}`} />
      <span className={`h-full rounded-bar bg-draw ${widthClass(draw)}`} />
      {/* dernier segment : le reste de la barre */}
      <span className="h-full flex-1 rounded-bar bg-away" />
    </div>
  );
}
