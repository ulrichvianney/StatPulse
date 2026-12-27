import path from "node:path";
import type { NextConfig } from "next";

// Image Docker de production (infra/Dockerfile.web, docs/adr/0015) : sortie autonome, traçage
// des dépendances depuis la racine du mono-repo (paquets du workspace compris).
const standalone =
  process.env.NEXT_OUTPUT === "standalone"
    ? { output: "standalone" as const, outputFileTracingRoot: path.resolve(process.cwd(), "../..") }
    : {};

const nextConfig: NextConfig = {
  ...standalone,
  cacheComponents: true,
  partialPrefetching: true,
  // Les paquets du workspace sont publiés en TypeScript source.
  transpilePackages: ["@statpulse/api-client", "@statpulse/ui-tokens"],
  // Le back-office n'est jamais indexé ni mis en cache (voir docs/adr/0013-back-office.md).
  async headers() {
    return [
      {
        source: "/admin/:path*",
        headers: [
          { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" },
          { key: "Cache-Control", value: "no-store" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
      {
        source: "/admin",
        headers: [
          { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" },
          { key: "Cache-Control", value: "no-store" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"] },
    },
  },
};

export default nextConfig;
