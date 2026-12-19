import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // Les paquets du workspace sont publiés en TypeScript source.
  transpilePackages: ["@statpulse/api-client", "@statpulse/ui-tokens"],
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"] },
    },
  },
};

export default nextConfig;
