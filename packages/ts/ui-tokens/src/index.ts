/** Tokens de design partagés (valeurs provisoires). */

export const colors = {
  background: "#0b1220",
  surface: "#131c2e",
  border: "#24324d",
  foreground: "#e8edf6",
  muted: "#8fa0bd",
  primary: "#3b82f6",
  success: "#22c55e",
  warning: "#f59e0b",
  danger: "#ef4444",
} as const;

export const typography = {
  fontFamily: "System",
  size: { xs: 12, sm: 14, md: 16, lg: 20, xl: 28 },
  weight: { regular: "400", medium: "500", bold: "700" },
} as const;

export const spacing = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32 } as const;

export const radii = { sm: 6, md: 12, lg: 20 } as const;

export const tokens = { colors, typography, spacing, radii } as const;
