import { Suspense } from "react";
import { colors, spacing } from "@statpulse/ui-tokens";
import { api } from "@/lib/api";
import { defaultLocale, messages } from "@/lib/messages";

const t = messages[defaultLocale];

async function ApiStatus() {
  const { data, error } = await api.GET("/health").catch(() => ({ data: undefined, error: true }));
  if (!data || error) {
    return <p style={{ color: colors.danger }}>{t.unreachable}</p>;
  }
  return (
    <dl>
      <dt>{t.apiStatus}</dt>
      <dd>{data.status}</dd>
      <dt>{t.version}</dt>
      <dd>{data.version}</dd>
      <dt>{t.database}</dt>
      <dd>{data.database}</dd>
    </dl>
  );
}

export default function Home() {
  return (
    <main style={{ padding: spacing.lg, maxWidth: 640, margin: "0 auto" }}>
      <h1>{t.title}</h1>
      <p>{t.tagline}</p>
      <Suspense fallback={<p>{t.loading}</p>}>
        <ApiStatus />
      </Suspense>
    </main>
  );
}
