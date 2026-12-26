"use client";
import { useState, type FormEvent } from "react";
import { Button, Field, inputClass, useT } from "@/components/admin/ui";
import { adminApi } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

export default function AdminLoginPage() {
  const t = useT();
  const setMe = useAdmin((s) => s.setMe);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    const { data, response } = await adminApi.POST("/v1/admin/auth/login", {
      body: { email: String(form.get("email")), password: String(form.get("password")), code: String(form.get("code")) },
    });
    setBusy(false);
    if (data) {
      setMe(data);
      return;
    }
    setError(response.status === 429 ? t.login.throttled : response.status === 403 ? t.login.forbidden : t.login.failed);
  };

  return (
    <form onSubmit={submit} className="mx-auto grid w-full max-w-sm gap-4 rounded-card border border-border bg-surface p-6" aria-labelledby="login-title">
      <h1 id="login-title" className="font-display text-2xl font-bold">{t.login.title}</h1>
      <p className="text-sm text-soft">{t.login.lead}</p>
      <Field label={t.login.email}>
        <input name="email" type="email" autoComplete="username" required className={inputClass} />
      </Field>
      <Field label={t.login.password}>
        <input name="password" type="password" autoComplete="current-password" required className={inputClass} />
      </Field>
      <Field label={t.login.code}>
        <input name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,8}" required className={inputClass} />
      </Field>
      {error ? (
        <p role="alert" className="text-sm text-negative" data-testid="login-error">
          {error}
        </p>
      ) : null}
      <Button type="submit" disabled={busy} testId="login-submit">
        {t.login.submit}
      </Button>
    </form>
  );
}
