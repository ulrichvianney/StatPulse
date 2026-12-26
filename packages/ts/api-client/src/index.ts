import createClient from "openapi-fetch";
import type { paths } from "./schema";

export type { components, paths } from "./schema";

/** Client typé de l'API StatPulse, généré depuis son OpenAPI (voir `pnpm gen:api`). */
export function createApiClient(baseUrl: string, fetchImpl?: (request: Request) => Promise<Response>) {
  return createClient<paths>({ baseUrl, fetch: fetchImpl });
}
