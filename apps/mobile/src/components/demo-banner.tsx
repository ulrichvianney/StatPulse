// Bandeau « Démo » permanent et discret quand l'API répond en mode démonstration.
import { Text, View } from "react-native";
import { shortDateTime } from "@/lib/format";
import { fill } from "@/lib/messages";
import { useLocale, useMessages } from "@/stores/locale";
import { useMetaStore } from "@/stores/meta";

export function DemoBanner() {
  const t = useMessages();
  const locale = useLocale();
  const mode = useMetaStore((s) => s.mode);
  const now = useMetaStore((s) => s.now);
  if (mode !== "demo" || !now) return null;
  const date = shortDateTime(now, locale);
  return (
    <View
      testID="demo-banner"
      className="items-center bg-primary-soft px-4 py-1"
      accessible
      accessibilityRole="text"
      accessibilityLabel={fill(t.common.demoBannerLabel, { date })}
    >
      {/* jamais tronqué : la date simulée doit rester lisible, texte agrandi compris */}
      <Text className="text-center font-body-semibold text-sm text-primary">{fill(t.common.demoBanner, { date })}</Text>
    </View>
  );
}
