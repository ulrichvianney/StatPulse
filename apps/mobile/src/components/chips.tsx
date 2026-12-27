// Puces filtrantes horizontales (compétitions) et onglets segmentés (fiche match).
import { Pressable, ScrollView, Text, useWindowDimensions, View } from "react-native";

// Au-delà de ce grossissement du texte (réglage d'accessibilité), les onglets segmentés
// s'empilent : côte à côte, « Probabilités » se couperait au milieu du mot.
export const STACK_FONT_SCALE = 1.3;

type Option<T> = { value: T; label: string };

export function Chips<T extends string | number>({
  options,
  selected,
  onSelect,
  label,
}: {
  options: Option<T>[];
  selected: T;
  onSelect: (value: T) => void;
  label: string;
}) {
  return (
    <ScrollView
      horizontal
      showsHorizontalScrollIndicator={false}
      accessibilityLabel={label}
      className="-mx-5"
      contentContainerClassName="gap-2 px-5"
    >
      {options.map((o) => {
        const active = o.value === selected;
        return (
          <Pressable
            key={String(o.value)}
            onPress={() => onSelect(o.value)}
            accessibilityRole="button"
            accessibilityState={{ selected: active }}
            className={`min-h-11 justify-center rounded-chip border px-4 ${
              active ? "border-primary bg-primary" : "border-border bg-surface"
            }`}
          >
            <Text className={`font-body-semibold text-md ${active ? "text-on-primary" : "text-soft"}`}>
              {o.label}
            </Text>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

export function Segmented<T extends string>({
  options,
  selected,
  onSelect,
  testIDPrefix = "tab",
}: {
  options: Option<T>[];
  selected: T;
  onSelect: (value: T) => void;
  testIDPrefix?: string;
}) {
  const stacked = useWindowDimensions().fontScale >= STACK_FONT_SCALE;
  return (
    <View
      className={`gap-1 border border-border bg-surface p-1 ${stacked ? "rounded-card" : "flex-row rounded-pill"}`}
      accessibilityRole="tablist"
      testID={stacked ? "segmented-stacked" : undefined}
    >
      {options.map((o) => {
        const active = o.value === selected;
        return (
          <Pressable
            key={o.value}
            onPress={() => onSelect(o.value)}
            accessibilityRole="tab"
            accessibilityLabel={o.label}
            accessibilityState={{ selected: active }}
            testID={`${testIDPrefix}-${o.value}`}
            className={`min-h-11 items-center justify-center rounded-pill px-3 ${stacked ? "" : "flex-1"} ${active ? "bg-primary" : ""}`}
          >
            {/* côte à côte, un libellé trop long est réduit plutôt que coupé */}
            <Text
              className={`text-center font-body-semibold text-md ${active ? "text-on-primary" : "text-soft"}`}
              numberOfLines={stacked ? undefined : 1}
              adjustsFontSizeToFit={!stacked}
            >
              {o.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}
