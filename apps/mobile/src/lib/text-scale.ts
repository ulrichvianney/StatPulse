// Grossissement du texte (réglage d'accessibilité) à partir duquel les rangées s'empilent :
// côte à côte, « Probabilités » ou « Notifications » se couperaient au milieu du mot.
import { useWindowDimensions } from "react-native";

export const STACK_FONT_SCALE = 1.3;

// Android transmet l'échelle en float : son palier 1,3 arrive en 1,2999999523…, d'où la marge.
const FLOAT_MARGIN = 0.01;

export function isLargeText(fontScale: number): boolean {
  return fontScale >= STACK_FONT_SCALE - FLOAT_MARGIN;
}

/** Vrai quand le texte est assez grossi pour empiler les rangées (voir STACK_FONT_SCALE). */
export function useLargeText(): boolean {
  return isLargeText(useWindowDimensions().fontScale);
}
