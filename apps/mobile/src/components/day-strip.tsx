// Barre des jours de l'écran des matchs (#85) : deux semaines qui défilent autour d'aujourd'hui
// (ou du jour choisi dans le calendrier, tant qu'on ne sort pas de ses deux semaines), le jour
// choisi toujours visible, et le bouton du calendrier. Chaque jour est un onglet lu en entier (« Demain, dimanche 28 décembre »).
import { type ComponentRef, useEffect, useRef, useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { dayChip, keepAnchor, stripAnchor, stripDays } from "@/lib/days";
import { useLocale, useMessages } from "@/stores/locale";
import { CalendarIcon } from "./icons";

const LEAD = 40; // marge à gauche du jour choisi quand la barre défile jusqu'à lui

export function DayStrip({
  day,
  today,
  onSelect,
  onOpenCalendar,
}: {
  day: string;
  today: string;
  onSelect: (day: string) => void;
  onOpenCalendar: () => void;
}) {
  const t = useMessages();
  const locale = useLocale();
  // référence de la barre gardée tant que le jour choisi y figure ; recalculée s'il en sort ou si
  // la date du jour change (minuit, horloge de la démo)
  const [strip, setStrip] = useState(() => ({ anchor: stripAnchor(day, today), today }));
  const anchor = strip.today === today ? keepAnchor(strip.anchor, day, today) : stripAnchor(day, today);
  if (anchor !== strip.anchor || today !== strip.today) setStrip({ anchor, today });
  const days = stripDays(anchor);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const positions = useRef(new Map<string, number>());
  const shown = useRef(anchor); // référence de la barre affichée

  useEffect(() => {
    // nouvelle barre : les positions relevées sont celles de l'ancienne ; le jour choisi y est amené
    // sans animation à sa mise en page (onLayout ci-dessous)
    if (shown.current !== anchor) {
      shown.current = anchor;
      return;
    }
    const x = positions.current.get(day);
    if (x !== undefined) scroll.current?.scrollTo({ x: Math.max(0, x - LEAD), animated: true });
  }, [day, anchor]);

  return (
    <View className="flex-row items-center gap-2">
      <ScrollView
        ref={scroll}
        horizontal
        showsHorizontalScrollIndicator={false}
        // onglets, comme le sélecteur segmenté : « Demain, lundi 28 décembre, onglet, sélectionné »
        accessibilityRole="tablist"
        accessibilityLabel={t.days.label}
        className="-ml-5 flex-1"
        contentContainerClassName="gap-2 pl-5 pr-1"
        testID="day-strip"
      >
        {days.map((d) => {
          const chip = dayChip(d, today, locale, t.matches);
          const active = d === day;
          return (
            <Pressable
              key={d}
              onPress={() => onSelect(d)}
              onLayout={(e) => {
                const x = e.nativeEvent.layout.x;
                positions.current.set(d, x);
                // première mise en page : le jour choisi est amené à l'écran sans animation
                if (active) scroll.current?.scrollTo({ x: Math.max(0, x - LEAD), animated: false });
              }}
              accessibilityRole="tab"
              accessibilityLabel={chip.spoken}
              accessibilityState={{ selected: active }}
              testID={`day-${d}`}
              className={`min-h-11 min-w-16 items-center justify-center rounded-md border px-3 py-1.5 ${
                active ? "border-primary bg-primary" : "border-border bg-surface active:opacity-80"
              }`}
            >
              <Text className={`font-body-semibold text-sm ${active ? "text-on-primary" : "text-soft"}`}>{chip.top}</Text>
              <Text className={`font-body text-xs ${active ? "text-on-primary" : "text-muted"}`}>{chip.bottom}</Text>
            </Pressable>
          );
        })}
      </ScrollView>
      <Pressable
        onPress={onOpenCalendar}
        accessibilityRole="button"
        accessibilityLabel={t.days.calendar}
        testID="open-calendar"
        className="h-11 w-11 items-center justify-center rounded-full border border-border bg-surface active:opacity-80"
      >
        <CalendarIcon size={20} color={colors.soft} />
      </Pressable>
    </View>
  );
}
