// Règles du formulaire de compte, sans React (testées). Le serveur refait tous les contrôles.
import { ApiError } from "./api";
import type { Messages } from "./messages";

export const COUNTRIES = ["FR", "BE", "CH", "LU", "MC", "CA"] as const;
export const PASSWORD_MIN = 10;

export const validEmail = (email: string) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim());

/** « 31/12/2000 » -> « 2000-12-31 », ou null si la date n'existe pas. */
export function parseBirthDate(text: string): string | null {
  const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(text.trim());
  if (!m) return null;
  const [d, mo, y] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const date = new Date(Date.UTC(y, mo - 1, d));
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== mo - 1 || date.getUTCDate() !== d) return null;
  return `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

/** 18 ans révolus à la date `today` (AAAA-MM-JJ, jour local). */
export function isAdult(birth: string, today: string): boolean {
  const [by, bm, bd] = birth.split("-").map(Number);
  const [ty, tm, td] = today.split("-").map(Number);
  const age = ty - by - (tm < bm || (tm === bm && td < bd) ? 1 : 0);
  return age >= 18;
}

/**
 * Pays proposés à l'inscription : ceux de `LAUNCH_COUNTRIES` (/v1/config), sans saisie libre ;
 * liste vide ou configuration pas encore reçue : la liste courante, avec saisie libre.
 */
export function countryChoices(launch: readonly string[] | undefined): { choices: readonly string[]; other: boolean } {
  return launch?.length ? { choices: launch, other: false } : { choices: COUNTRIES, other: true };
}

/** Code à 2 lettres, et pays ouvert si la liste des pays de lancement n'est pas vide. */
export const validCountry = (code: string, launch: readonly string[] = []) =>
  /^[A-Z]{2}$/.test(code) && (launch.length === 0 || launch.includes(code));

/** Message d'erreur d'une réponse de l'API d'authentification. */
export function authError(error: unknown, t: Messages["account"]["errors"], mode: "register" | "login"): string {
  if (!(error instanceof ApiError)) return t.generic;
  if (error.status === 409 && mode === "register") return t.emailTaken;
  if (error.status === 401) return t.credentials;
  if (error.status === 429) return t.tooMany;
  if (error.status === 422 && error.code === "country_not_available") return t.countryUnavailable;
  if (error.status === 422 && /18/.test(error.message)) return t.underage;
  return t.generic;
}

/** Première connexion Apple/Google : le serveur demande date de naissance et pays. */
export const needsProfile = (detail: unknown) =>
  (detail as { detail?: { code?: string } } | undefined)?.detail?.code === "profile_required";
