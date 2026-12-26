"use client";
// Formulaires des liens par e-mail (docs/adr/0014-e-mails-transactionnels.md) : demander un
// lien (suppression du compte, mot de passe oublié), puis l'utiliser depuis la page du lien.
// Appels directs à l'API publique (CORS limité à SITE_URL), client généré (règle 7).
import { createApiClient } from "@statpulse/api-client";
import { useState, type FormEvent } from "react";
import type { Locale, Messages } from "@/lib/messages";

type Texts = Messages["emailLink"];
type Status = { ok: boolean; text: string } | null;

const inputClass =
  "w-full max-w-md rounded-sm border border-border-strong bg-background px-3 py-2 text-base text-foreground focus-visible:outline-2 focus-visible:outline-primary";
const buttonClass =
  "w-fit rounded-pill px-5 py-2 font-body-semibold text-base disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";

const client = (apiBase: string) => createApiClient(apiBase.replace(/\/v1\/?$/, ""));

function StatusLine({ status }: { status: Status }) {
  if (!status) return null;
  return (
    <p role={status.ok ? "status" : "alert"} data-testid="email-link-status" className={`text-base ${status.ok ? "text-positive" : "text-negative"}`}>
      {status.text}
    </p>
  );
}

/** Demande d'un lien : la réponse est la même que le compte existe ou non. */
export function RequestLinkForm({ apiBase, locale, purpose, t }: { apiBase: string; locale: Locale; purpose: "delete" | "reset"; t: Texts }) {
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<Status>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const email = String(new FormData(event.currentTarget).get("email") ?? "").trim();
    setBusy(true);
    setStatus(null);
    try {
      const api = client(apiBase);
      const body = { email, locale };
      const { response } =
        purpose === "delete"
          ? await api.POST("/v1/account/deletion-request", { body })
          : await api.POST("/v1/auth/password-reset-request", { body });
      if (response.status === 202) setStatus({ ok: true, text: t.sent });
      else if (response.status === 429) setStatus({ ok: false, text: t.tooMany });
      else if (response.status === 422) setStatus({ ok: false, text: t.invalidEmail });
      else setStatus({ ok: false, text: t.failed });
    } catch {
      setStatus({ ok: false, text: t.failed });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-3" data-testid={`request-${purpose}`}>
      <label className="grid gap-1 text-base text-soft">
        <span>{t.emailLabel}</span>
        <input name="email" type="email" autoComplete="email" required maxLength={254} className={inputClass} />
      </label>
      <button type="submit" disabled={busy} className={`${buttonClass} bg-primary text-on-primary hover:opacity-90`}>
        {busy ? t.sending : t.send}
      </button>
      <StatusLine status={status} />
    </form>
  );
}

/** Confirmation de la suppression depuis le lien reçu (ouvrir le lien ne supprime rien). */
export function ConfirmDeletion({ apiBase, token, t }: { apiBase: string; token: string; t: Texts }) {
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<Status>(null);
  const [done, setDone] = useState(false);

  async function confirm() {
    setBusy(true);
    setStatus(null);
    try {
      const { response } = await client(apiBase).POST("/v1/account/deletion-confirm", { body: { token } });
      if (response.status === 204) {
        setDone(true);
        setStatus({ ok: true, text: t.deleted });
      } else setStatus({ ok: false, text: response.status === 410 || response.status === 422 ? t.expired : t.failed });
    } catch {
      setStatus({ ok: false, text: t.failed });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-3" data-testid="confirm-deletion">
      {done ? null : (
        <button type="button" onClick={confirm} disabled={busy} className={`${buttonClass} border border-negative text-negative hover:bg-negative-bg`}>
          {busy ? t.deleting : t.confirmDelete}
        </button>
      )}
      <StatusLine status={status} />
    </div>
  );
}

/** Nouveau mot de passe depuis le lien reçu ; tous les appareils sont déconnectés. */
export function ResetPasswordForm({ apiBase, token, t }: { apiBase: string; token: string; t: Texts }) {
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<Status>(null);
  const [done, setDone] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    if (password !== String(form.get("confirm") ?? "")) {
      setStatus({ ok: false, text: t.mismatch });
      return;
    }
    setBusy(true);
    setStatus(null);
    try {
      const { response } = await client(apiBase).POST("/v1/auth/password-reset", { body: { token, password } });
      if (response.status === 204) {
        setDone(true);
        setStatus({ ok: true, text: t.passwordChanged });
      } else setStatus({ ok: false, text: response.status === 410 ? t.expired : response.status === 422 ? t.passwordRule : t.failed });
    } catch {
      setStatus({ ok: false, text: t.failed });
    } finally {
      setBusy(false);
    }
  }

  if (done) return <StatusLine status={status} />;
  return (
    <form onSubmit={submit} className="grid gap-3" data-testid="reset-password">
      <label className="grid gap-1 text-base text-soft">
        <span>{t.passwordLabel}</span>
        <input name="password" type="password" autoComplete="new-password" required minLength={10} maxLength={128} className={inputClass} />
      </label>
      <label className="grid gap-1 text-base text-soft">
        <span>{t.confirmLabel}</span>
        <input name="confirm" type="password" autoComplete="new-password" required minLength={10} maxLength={128} className={inputClass} />
      </label>
      <p className="text-sm text-muted">{t.passwordRule}</p>
      <button type="submit" disabled={busy} className={`${buttonClass} bg-primary text-on-primary hover:opacity-90`}>
        {busy ? t.saving : t.savePassword}
      </button>
      <StatusLine status={status} />
    </form>
  );
}
