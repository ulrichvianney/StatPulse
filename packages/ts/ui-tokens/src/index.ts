/**
 * Tokens de design partagés, repris de `docs/design/design-ref/DESIGN.md`.
 *
 * Mêmes valeurs que `theme.css` (un test échoue si les deux divergent) : les classes
 * Tailwind (`bg-surface`, `text-muted`...) et les API qui n'acceptent qu'une couleur
 * (navigation, `ActivityIndicator`) utilisent la même source.
 */

export const colors = {
  background: "#0b1020",
  surface: "#151b2e",
  raised: "#1e2740", // surface secondaire, puces
  nav: "#0f1528", // barre d'onglets
  border: "#242c44",
  borderStrong: "#2e3753", // pointillés
  foreground: "#f2f4f8",
  soft: "#c9cfdc", // texte secondaire
  muted: "#9aa3b8", // texte discret
  faint: "#8d96ac", // mentions
  subtle: "#6f7891", // « vs »
  primary: "#c8f169", // accent unique
  onPrimary: "#0b1020",
  primarySoft: "#2a2f1a", // badge VIP, coche
  primarySelected: "#18210f", // formule sélectionnée
  home: "#c8f169",
  draw: "#4a5472",
  away: "#8c96b2",
  positive: "#c8f169",
  positiveBg: "#2a3a16",
  negative: "#f0b35a",
  negativeBg: "#3a2a16",
  confidenceHigh: "#c8f169",
  confidenceMedium: "#e8b44c",
  confidenceLow: "#8c96b2",
  warning: "#e8b44c",
  danger: "#f08a8a", // erreurs (contraste ≥ 4,5 sur le fond)
} as const;

/** Familles chargées par l'app (expo-font) : une famille par graisse. */
export const fonts = {
  display: "SpaceGrotesk_700Bold",
  displaySemibold: "SpaceGrotesk_600SemiBold",
  body: "Inter_400Regular",
  bodyMedium: "Inter_500Medium",
  bodySemibold: "Inter_600SemiBold",
  bodyBold: "Inter_700Bold",
} as const;

export const typography = {
  fontFamily: "Inter",
  size: { xs: 11, sm: 12, md: 13, base: 14, lg: 16, xl: 17, "2xl": 24, "3xl": 28, "4xl": 30 },
  weight: { regular: "400", medium: "500", semibold: "600", bold: "700" },
} as const;

export const spacing = { xs: 4, sm: 8, md: 12, lg: 16, xl: 20, "2xl": 24 } as const;

export const radii = { bar: 5, sm: 8, md: 12, chip: 18, card: 16, pill: 27 } as const;

/** Zone tactile minimale (DESIGN.md). */
export const touchTarget = 44;

export const tokens = { colors, fonts, typography, spacing, radii, touchTarget } as const;
