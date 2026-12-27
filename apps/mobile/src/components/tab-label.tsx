// Libellé d'un onglet de la barre du bas, jamais coupé ni poussé sous la barre de gestes :
// - iOS : taille fixe, comme la barre native ; l'appui long ouvre la loupe du système (Large
//   Content Viewer, titre fourni par la barre d'onglets) ;
// - Android : grossi avec le réglage du texte, plafonné à TAB_LABEL_MAX_SCALE.
// L'écran ouvert et les lecteurs d'écran donnent le nom complet.
import { Platform, Text } from "react-native";

export const TAB_LABEL_MAX_SCALE = 1.3;

export function TabLabel({ focused, children }: { focused: boolean; children: string }) {
  return (
    <Text
      allowFontScaling={Platform.OS !== "ios"}
      maxFontSizeMultiplier={TAB_LABEL_MAX_SCALE}
      numberOfLines={1}
      className={`font-body-semibold text-[11px] ${focused ? "text-primary" : "text-muted"}`}
    >
      {children}
    </Text>
  );
}
