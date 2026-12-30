// Pages du site que les stores ouvrent (assistance, confidentialité, suppression du compte…),
// vérifiées en ligne sur un site déployé : la répétition locale ou, plus tard, la production.
import { Findings } from "./findings.ts";

export const SITE_PATHS = [
  "/fr/support",
  "/en/support",
  "/fr/legal/privacy",
  "/en/legal/privacy",
  "/fr/legal/terms",
  "/en/legal/terms",
  "/fr/account-deletion",
  "/en/account-deletion",
  "/fr/responsible-gaming",
] as const;

export type Fetch = (url: string) => Promise<{ status: number; text: () => Promise<string> }>;

export async function checkSite(base: string | undefined, fetchUrl: Fetch): Promise<Findings> {
  const f = new Findings("Site en ligne");
  if (!base) {
    f.warn("site non vérifié en ligne : relancer avec --site https://… (répétition ou production)");
    return f;
  }
  const root = base.replace(/\/+$/, "");
  for (const path of SITE_PATHS) {
    try {
      const response = await fetchUrl(`${root}${path}`);
      const body = response.status === 200 ? await response.text() : "";
      f.check(response.status === 200 && /<h1[\s>]/.test(body), `${path} : HTTP ${response.status}`);
    } catch (e) {
      f.error(`${path} : injoignable (${(e as Error).message})`);
    }
  }
  return f;
}
