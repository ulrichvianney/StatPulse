// Cadre commun d'un écran : zone sûre, bandeau démo, défilement, tirer pour actualiser.
import { RefreshControl, ScrollView, View } from "react-native";
import { SafeAreaView as RawSafeAreaView } from "react-native-safe-area-context";
import { withUniwind } from "uniwind";
import { colors } from "@statpulse/ui-tokens";
import { DemoBanner } from "./demo-banner";
import { OfflineNotice } from "./states";

const SafeAreaView = withUniwind(RawSafeAreaView);

type Props = {
  children: React.ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
  scroll?: boolean;
  edges?: ("top" | "bottom")[];
};

export function Screen({ children, refreshing = false, onRefresh, scroll = true, edges = ["top"] }: Props) {
  const body = (
    <View className="gap-4 px-5 pb-8 pt-4">
      <OfflineNotice />
      {children}
    </View>
  );
  return (
    <SafeAreaView edges={edges} className="flex-1 bg-background">
      <DemoBanner />
      {scroll ? (
        <ScrollView
          className="flex-1"
          contentInsetAdjustmentBehavior="automatic"
          refreshControl={
            onRefresh ? (
              <RefreshControl
                refreshing={refreshing}
                onRefresh={onRefresh}
                tintColor={colors.primary}
                colors={[colors.primary]}
                progressBackgroundColor={colors.surface}
              />
            ) : undefined
          }
        >
          {body}
        </ScrollView>
      ) : (
        body
      )}
    </SafeAreaView>
  );
}
