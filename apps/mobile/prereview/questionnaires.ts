// Réponses préparées aux questionnaires (docs/stores/questionnaires.md) comparées à ce que l'app
// et le serveur collectent vraiment : tables qui contiennent des données d'un utilisateur, et
// dépendances de l'app. Un écart est une erreur : une déclaration fausse peut valoir un retrait.
import { Findings } from "./findings.ts";

/** Dépendances qui transmettent ou recueillent des données : citées dans les questionnaires. */
export const DATA_SDKS: Record<string, string> = {
  "react-native-purchases": "RevenueCat : historique d'achats, identifiant d'utilisateur",
  "expo-notifications": "Expo Push, APNs, FCM : jeton de notification",
  "expo-apple-authentication": "connexion avec Apple : adresse e-mail",
  "expo-auth-session": "connexion avec Google : jeton d'identité",
  "expo-image-picker": "capture d'écran jointe à un avis",
};

/** Dépendances sans collecte : interface, navigation, stockage local, outils du build. */
export const LOCAL_ONLY = [
  "@expo-google-fonts/inter",
  "@expo-google-fonts/space-grotesk",
  "@react-native-async-storage/async-storage",
  "@react-native-community/netinfo",
  "@statpulse/api-client",
  "@statpulse/ui-tokens",
  "@tanstack/query-async-storage-persister",
  "@tanstack/react-query",
  "@tanstack/react-query-persist-client",
  "expo",
  "expo-application",
  "expo-constants",
  "expo-crypto",
  "expo-dev-client",
  "expo-device",
  "expo-file-system",
  "expo-font",
  "expo-linking",
  "expo-localization",
  "expo-router",
  "expo-secure-store",
  "expo-splash-screen",
  "expo-status-bar",
  "expo-system-ui",
  "expo-web-browser",
  "react",
  "react-native",
  "react-native-gesture-handler",
  "react-native-reanimated",
  "react-native-safe-area-context",
  "react-native-screens",
  "react-native-svg",
  "react-native-worklets",
  "tailwindcss",
  "uniwind",
  "zustand",
] as const;

export function checkQuestionnaires(
  markdown: string,
  userTables: Record<string, readonly string[]>,
  dependencies: readonly string[],
): Findings {
  const f = new Findings("Questionnaires (données collectées)");
  const cited = (name: string) => markdown.includes(`\`${name}\``) || markdown.includes(`\`${name}.`);

  for (const table of Object.keys(userTables).sort()) {
    f.check(cited(table), `table \`${table}\` (${userTables[table].length} colonnes) dans l'inventaire des données`);
  }
  for (const dep of dependencies) {
    if (dep in DATA_SDKS) {
      f.check(cited(dep), `${dep} (${DATA_SDKS[dep]}) cité dans les questionnaires`);
    } else if (!(LOCAL_ONLY as readonly string[]).includes(dep)) {
      f.error(
        `${dep} : dépendance non classée ; dire si elle collecte des données (prereview/questionnaires.ts), puis mettre à jour les questionnaires`,
      );
    }
  }
  for (const dep of Object.keys(DATA_SDKS)) {
    if (!dependencies.includes(dep)) f.warn(`${dep} n'est plus une dépendance : retirer sa déclaration des questionnaires`);
  }
  return f;
}
