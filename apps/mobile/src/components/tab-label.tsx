// Libellé d'un onglet de la barre du bas. Grossi avec le réglage du texte, mais plafonné (comme
// la barre d'onglets d'iOS) pour ne jamais être coupé ni passer sous la barre de gestes ; l'écran
// ouvert et les lecteurs d'écran donnent le nom complet.
import { Text } from "react-native";

export const TAB_LABEL_MAX_SCALE = 1.3;

export function TabLabel({ focused, children }: { focused: boolean; children: string }) {
  return (
    <Text
      maxFontSizeMultiplier={TAB_LABEL_MAX_SCALE}
      numberOfLines={1}
      className={`font-body-semibold text-[11px] ${focused ? "text-primary" : "text-muted"}`}
    >
      {children}
    </Text>
  );
}
