"use client";
// Composants communs du back-office (Tailwind uniquement, tokens du thème partagé).
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { errorText } from "@/lib/admin-api";
import { adminMessages, type AdminMessages } from "@/lib/admin-messages";
import { useAdmin } from "@/stores/admin";

export function useT(): AdminMessages {
  return adminMessages[useAdmin((s) => s.locale)];
}

export function fill(text: string, values: Record<string, string | number>): string {
  return text.replace(/\{(\w+)\}/g, (m, k: string) => (k in values ? String(values[k]) : m));
}

export function useCanWrite(role: "operator" | "admin"): boolean {
  const me = useAdmin((s) => s.me);
  const rank = { viewer: 0, operator: 1, admin: 2 } as const;
  return !!me && rank[me.role] >= rank[role];
}

export function formatDate(iso: string | null | undefined, locale: "fr" | "en"): string {
  if (!iso) return "–";
  return new Intl.DateTimeFormat(locale === "fr" ? "fr-FR" : "en-GB", { dateStyle: "short", timeStyle: "short" }).format(new Date(iso));
}

type Load<T> = { data: T | null; error: string | null; loading: boolean; reload: () => void };

/** Lecture d'un endpoint au montage, avec rechargement après une action. */
export function useLoad<T>(load: () => Promise<{ data?: T; error?: unknown }>, deps: unknown[] = []): Load<T> {
  const t = useT();
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  const latest = useRef(load);
  useEffect(() => {
    latest.current = load;
  });
  const key = JSON.stringify(deps);
  useEffect(() => {
    let alive = true;
    latest.current().then(
      ({ data, error }) => alive && setState({ data: data ?? null, error: error ? errorText(error, t.common.error) : null, loading: false }),
      () => alive && setState({ data: null, error: t.common.error, loading: false }),
    );
    return () => {
      alive = false;
    };
  }, [key, tick, t.common.error]);
  return { ...state, reload: () => setTick((n) => n + 1) };
}

export function Page({ title, lead, children }: { title: string; lead?: string; children: ReactNode }) {
  return (
    <div className="grid gap-6">
      <div className="grid gap-2">
        <h1 className="font-display text-3xl font-bold">{title}</h1>
        {lead ? <p className="max-w-3xl text-base text-soft">{lead}</p> : null}
      </div>
      {children}
    </div>
  );
}

export function Section({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <section className="grid gap-3 rounded-card border border-border bg-surface p-4" data-testid={testId}>
      <h2 className="font-display text-xl font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export function State({ load, children }: { load: { loading: boolean; error: string | null; reload: () => void }; children: ReactNode }) {
  const t = useT();
  if (load.loading) return <p role="status" className="text-base text-muted">{t.common.loading}</p>;
  if (load.error)
    return (
      <p role="alert" className="flex flex-wrap items-center gap-3 text-base text-negative">
        {load.error}
        <Button kind="ghost" onClick={load.reload}>{t.common.retry}</Button>
      </p>
    );
  return <>{children}</>;
}

export function Table({ head, children, empty }: { head: readonly string[]; children: ReactNode; empty?: boolean }) {
  const t = useT();
  if (empty) return <p className="text-base text-muted">{t.common.none}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-left text-sm">
        <thead>
          <tr className="text-muted">
            {head.map((h) => (
              <th key={h} scope="col" className="border-b border-border py-2 pr-3 font-body-medium">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function Td({ children, mono = false }: { children: ReactNode; mono?: boolean }) {
  return <td className={`border-b border-border py-2 pr-3 align-top ${mono ? "font-mono text-xs break-words" : ""}`}>{children}</td>;
}

export function Button({
  children,
  kind = "primary",
  type = "button",
  onClick,
  disabled,
  testId,
}: {
  children: ReactNode;
  kind?: "primary" | "ghost" | "danger";
  type?: "button" | "submit";
  onClick?: () => void;
  disabled?: boolean;
  testId?: string;
}) {
  const styles = {
    primary: "bg-primary text-on-primary hover:opacity-90",
    ghost: "border border-border-strong text-foreground hover:bg-background",
    danger: "border border-negative text-negative hover:bg-negative-bg",
  }[kind];
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      data-testid={testId}
      className={`rounded-pill px-4 py-1.5 font-body-semibold text-sm disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${styles}`}
    >
      {children}
    </button>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid gap-1 text-sm text-soft">
      <span>{label}</span>
      {children}
    </label>
  );
}

export const inputClass =
  "rounded-sm border border-border-strong bg-background px-3 py-2 text-base text-foreground focus-visible:outline-2 focus-visible:outline-primary";

export function Feedback({ message }: { message: { ok: boolean; text: string } | null }) {
  if (!message) return null;
  return (
    <p role={message.ok ? "status" : "alert"} data-testid="feedback" className={`text-sm ${message.ok ? "text-positive" : "text-negative"}`}>
      {message.text}
    </p>
  );
}

/** Action motivée : motif obligatoire (10 caractères minimum) et confirmation explicite. */
export function ReasonForm({
  prompt,
  submitLabel,
  onSubmit,
  onCancel,
  extra,
  testId,
}: {
  prompt: string;
  submitLabel: string;
  onSubmit: (reason: string) => Promise<void>;
  onCancel: () => void;
  extra?: ReactNode;
  testId?: string;
}) {
  const t = useT();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      await onSubmit(reason.trim());
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="grid gap-2 rounded-sm border border-border-strong bg-background p-3" data-testid={testId}>
      <p className="text-sm text-soft">{prompt}</p>
      {extra}
      <Field label={t.common.reason}>
        <textarea required minLength={10} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} className={inputClass} rows={2} name="reason" />
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" kind="danger" disabled={busy || reason.trim().length < 10}>{submitLabel}</Button>
        <Button kind="ghost" onClick={onCancel}>{t.common.cancel}</Button>
      </div>
    </form>
  );
}
