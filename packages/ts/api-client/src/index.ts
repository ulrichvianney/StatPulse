import createClient from "openapi-fetch";
import type { paths } from "./schema";

export type { components, paths } from "./schema";

/** Client typé de l'API StatPulse, généré depuis son OpenAPI (voir `pnpm gen:api`). */
export function createApiClient(baseUrl: string) {
  return createClient<paths>({ baseUrl });
}
