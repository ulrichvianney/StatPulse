import { Suspense } from "react";
import { Header } from "@/components/header";
import { HealthCard, HealthLoading } from "@/components/health-card";
import { api } from "@/lib/api";

async function ApiStatus() {
  const health = await api.GET("/health").then(
    ({ data }) => data ?? null,
    () => null,
  );
  return <HealthCard health={health} />;
}

export default function Home() {
  return (
    <main className="mx-auto grid max-w-2xl gap-6 p-6">
      <Header />
      <Suspense fallback={<HealthLoading />}>
        <ApiStatus />
      </Suspense>
    </main>
  );
}
