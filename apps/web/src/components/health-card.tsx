"use client";

import type { components } from "@statpulse/api-client";
import { useMessages } from "@/stores/locale";

type Health = components["schemas"]["HealthResponse"];

export function HealthLoading() {
  return <p className="text-muted">{useMessages().loading}</p>;
}

export function HealthCard({ health }: { health: Health | null }) {
  const t = useMessages();
  if (!health) return <p className="text-danger">{t.unreachable}</p>;

  const rows = [
    [t.apiStatus, health.status],
    [t.version, health.version],
    [t.database, health.database],
  ];
  return (
    <dl className="grid gap-2 rounded-md border border-border bg-surface p-4">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4">
          <dt className="text-muted">{label}</dt>
          <dd className="font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
