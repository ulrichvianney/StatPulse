// Puces filtrantes horizontales (compétitions) et onglets segmentés (fiche match).
import { Pressable, ScrollView, Text, View } from "react-native";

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
}: {
  options: Option<T>[];
  selected: T;
  onSelect: (value: T) => void;
}) {
  return (
    <View className="flex-row gap-1 rounded-pill border border-border bg-surface p-1" accessibilityRole="tablist">
      {options.map((o) => {
        const active = o.value === selected;
        return (
          <Pressable
            key={o.value}
            onPress={() => onSelect(o.value)}
            accessibilityRole="tab"
            accessibilityState={{ selected: active }}
            testID={`tab-${o.value}`}
            className={`min-h-11 flex-1 items-center justify-center rounded-pill ${active ? "bg-primary" : ""}`}
          >
            <Text className={`font-body-semibold text-md ${active ? "text-on-primary" : "text-soft"}`}>
              {o.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}
