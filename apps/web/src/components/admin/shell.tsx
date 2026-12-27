"use client";
// Coque du back-office : vérifie la session (/me) et renvoie vers la connexion sinon ; menu,
// langue, déconnexion. Les droits réels sont vérifiés par l'API à chaque appel.
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { adminApi } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";
import { fill, useT } from "./ui";

const LINKS = [
  ["/admin", "health"],
  ["/admin/beta", "beta"],
  ["/admin/feedback", "feedback"],
  ["/admin/data", "data"],
  ["/admin/journal", "journal"],
  ["/admin/models", "models"],
  ["/admin/flags", "flags"],
  ["/admin/users", "users"],
  ["/admin/audit", "audit"],
] as const;

export function AdminShell({ children }: { children: ReactNode }) {
  const t = useT();
  const pathname = usePathname();
  const router = useRouter();
  const { me, setMe, locale, setLocale } = useAdmin();
  const [checked, setChecked] = useState(false);
  const onLogin = pathname === "/admin/login";

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  useEffect(() => {
    if (me) return;
    let alive = true;
    adminApi.GET("/v1/admin/me").then(({ data }) => {
      if (!alive) return;
      if (data) setMe(data);
      setChecked(true);
    });
    return () => {
      alive = false;
    };
  }, [me, setMe]);

  useEffect(() => {
    if (!checked && !me) return;
    if (!me && !onLogin) router.replace("/admin/login");
    if (me && onLogin) router.replace("/admin");
  }, [checked, me, onLogin, router]);

  const logout = async () => {
    await adminApi.POST("/v1/admin/auth/logout");
    setMe(null);
    router.replace("/admin/login");
  };

  return (
    <>
      <header className="border-b border-border bg-nav">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-3">
          <span className="font-display text-lg font-bold">{t.title}</span>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {me ? (
              <span className="text-muted" data-testid="admin-identity">
                {me.email} · {me.role}
              </span>
            ) : null}
            <button
              type="button"
              onClick={() => setLocale(locale === "fr" ? "en" : "fr")}
              className="rounded-sm border border-border-strong px-2 py-1 text-soft hover:text-foreground"
            >
              {t.common.switchLanguage}
            </button>
            {me ? (
              <button type="button" onClick={logout} className="rounded-sm border border-border-strong px-2 py-1 text-soft hover:text-foreground" data-testid="logout">
                {t.common.logout}
              </button>
            ) : null}
          </div>
        </div>
        {me ? (
          <nav aria-label={t.title} className="mx-auto flex max-w-6xl flex-wrap gap-x-4 gap-y-1 px-4 pb-3">
            {LINKS.map(([href, key]) => (
              <Link
                key={href}
                href={href}
                aria-current={pathname === href ? "page" : undefined}
                className={`py-1 text-sm ${pathname === href ? "font-body-semibold text-primary" : "text-soft hover:text-foreground"}`}
              >
                {t.nav[key]}
              </Link>
            ))}
          </nav>
        ) : null}
      </header>
      <main id="content" className="mx-auto grid max-w-6xl gap-8 px-4 py-8">
        {me || onLogin ? children : <p role="status" className="text-muted">{t.common.loading}</p>}
      </main>
      {me ? <footer className="mx-auto max-w-6xl px-4 pb-8 text-xs text-faint">{fill(t.common.sessionEnds, { minutes: me.idle_minutes })}</footer> : null}
    </>
  );
}
