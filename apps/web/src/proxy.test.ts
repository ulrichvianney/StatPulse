// Proxy (#97) : pages légales par pays redirigées par le serveur (vrais 307 et 308).
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import { proxy } from "./proxy";

const go = (path: string) => proxy(new NextRequest(`http://localhost${path}`));

describe("proxy des pages légales par pays", () => {
  it("pays sans version : 307 vers la version générale ; majuscules : 308 vers les minuscules", () => {
    for (const [from, status, to] of [
      ["/fr/legal/privacy/fr", 307, "/fr/legal/privacy"],
      ["/fr/legal/privacy/zz", 307, "/fr/legal/privacy"],
      ["/en/legal/terms/CM", 308, "/en/legal/terms/cm"],
      ["/fr/legal/notice/Sn", 308, "/fr/legal/notice/sn"],
    ] as const) {
      const r = go(from);
      expect(r?.status).toBe(status);
      expect(new URL(r?.headers.get("location") ?? "").pathname).toBe(to);
    }
  });

  it("adresse canonique ou hors pages légales par pays : rien", () => {
    for (const path of ["/fr/legal/privacy/sn", "/fr/legal/privacy", "/fr/legal/methodology/sn", "/fr/legal/privacy/sen"]) {
      expect(go(path)).toBeUndefined();
    }
    expect(go("/legal/privacy")?.status).toBe(307); // sans langue : redirection habituelle
  });
});
