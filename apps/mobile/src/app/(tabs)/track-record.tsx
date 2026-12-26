import { Text } from "react-native";
import { Screen } from "@/components/screen";
import { useMessages } from "@/stores/locale";

export default function TrackRecordScreen() {
  const t = useMessages();
  return (
    <Screen>
      <Text accessibilityRole="header" className="font-display text-3xl text-foreground">
        {t.trackRecord.title}
      </Text>
    </Screen>
  );
}
