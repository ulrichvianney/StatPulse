// Variante de l'app (development, preview, production), calculée par app.config.ts au build.
import Constants from "expo-constants";

export function appVariant(): string | undefined {
  return (Constants.expoConfig?.extra as { variant?: string } | undefined)?.variant;
}
