// Calendrier du mois (#85) : un point sous les jours qui ont des matchs (`/v1/fixtures/days`,
// fuseau de l'appareil), les autres estompés mais choisissables. Semaines du lundi, de 12 mois en
// arrière à 3 mois en avant. Chaque jour est lu en entier (« Samedi 27 décembre, 12 matchs »).
import { useState } from "react";
import { Modal, Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { calendarDayLabel, monthCells, monthOf, monthTitle, shiftMonth, weekdayInitials } from "@/lib/days";
import { useFixtureDays } from "@/lib/queries";
import { useLocale, useMessages } from "@/stores/locale";
import { BackIcon, CloseIcon, ForwardIcon } from "./icons";
import { useAnnounce } from "./live-text";

export const CALENDAR_PAST_MONTHS = 12;
export const CALENDAR_FUTURE_MONTHS = 3;

/** Mois accessibles depuis `today` (AAAA-MM). */
export function calendarRange(today: string): { min: string; max: string } {
  const current = monthOf(today);
  return { min: shiftMonth(current, -CALENDAR_PAST_MONTHS), max: shiftMonth(current, CALENDAR_FUTURE_MONTHS) };
}

export function CalendarSheet({
  visible,
  day,
  today,
  onSelect,
  onClose,
}: {
  visible: boolean;
  day: string;
  today: string;
  onSelect: (day: string) => void;
  onClose: () => void;
}) {
  const t = useMessages();
  const locale = useLocale();
  // monté à l'ouverture (écran des matchs) : le mois du jour affiché
  const [month, setMonth] = useState(monthOf(day));
  const range = calendarRange(today);
  const counts = useFixtureDays(month, visible);
  const byDay = new Map((counts.data?.data ?? []).map((d) => [d.day, d.count]));
  const known = counts.isSuccess;
  const cells = monthCells(month);
  const weeks = Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));
  const title = monthTitle(month, locale);
  // nouveau mois lu par TalkBack (région live du titre) ; VoiceOver n'en a pas : annonce explicite,
  // sauf à l'ouverture
  useAnnounce(visible ? title : null, { initial: false });

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View className="flex-1 justify-end">
        {/* fond : toucher ferme ; ignoré par les lecteurs d'écran (bouton Fermer plus bas) */}
        <Pressable
          className="absolute inset-0 bg-background opacity-80"
          onPress={onClose}
          accessible={false}
          importantForAccessibility="no"
          testID="calendar-backdrop"
        />
        <View className="gap-4 rounded-t-card border border-border bg-surface px-5 pb-8 pt-5" accessibilityViewIsModal testID="calendar">
          <View className="flex-row items-center gap-2">
            <MonthButton
              label={t.calendar.previousMonth}
              disabled={month <= range.min}
              onPress={() => setMonth(shiftMonth(month, -1))}
              icon={<BackIcon size={20} color={colors.soft} />}
              testID="calendar-previous"
            />
            <Text
              accessibilityRole="header"
              accessibilityLiveRegion="polite"
              className="flex-1 text-center font-display-semibold text-lg text-foreground"
              testID="calendar-month"
            >
              {title}
            </Text>
            <MonthButton
              label={t.calendar.nextMonth}
              disabled={month >= range.max}
              onPress={() => setMonth(shiftMonth(month, 1))}
              icon={<ForwardIcon size={20} color={colors.soft} />}
              testID="calendar-next"
            />
          </View>
          {/* initiales des jours : déjà dans la phrase lue de chaque case */}
          <View className="flex-row" importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            {weekdayInitials(locale).map((initial, i) => (
              <Text key={i} className="flex-1 text-center font-body-medium text-xs text-subtle">
                {initial}
              </Text>
            ))}
          </View>
          <View className="gap-1">
            {weeks.map((week, w) => (
              <View key={w} className="flex-row">
                {week.map((cell, i) =>
                  cell ? (
                    <DayCell
                      key={cell}
                      day={cell}
                      count={known ? (byDay.get(cell) ?? 0) : undefined}
                      selected={cell === day}
                      isToday={cell === today}
                      label={calendarDayLabel(cell, known ? (byDay.get(cell) ?? 0) : undefined, today, locale, t.calendar)}
                      onPress={() => {
                        onSelect(cell);
                        onClose();
                      }}
                    />
                  ) : (
                    <View key={`empty-${i}`} className="flex-1" />
                  ),
                )}
              </View>
            ))}
          </View>
          <Text className="font-body text-sm text-muted">{t.calendar.legend}</Text>
          <Pressable
            onPress={onClose}
            accessibilityRole="button"
            testID="calendar-close"
            className="min-h-11 flex-row items-center justify-center gap-2 rounded-pill border border-border-strong px-4 active:opacity-80"
          >
            <CloseIcon size={18} color={colors.soft} />
            <Text className="font-body-semibold text-md text-soft">{t.calendar.close}</Text>
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

function DayCell({
  day,
  count,
  selected,
  isToday,
  label,
  onPress,
}: {
  day: string;
  count: number | undefined;
  selected: boolean;
  isToday: boolean;
  label: string;
  onPress: () => void;
}) {
  const quiet = count === 0 && !selected;
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ selected }}
      testID={`calendar-${day}`}
      className="min-h-11 flex-1 items-center justify-center py-1 active:opacity-80"
    >
      <View
        className={`h-9 w-9 items-center justify-center rounded-full ${
          selected ? "bg-primary" : isToday ? "border border-primary" : ""
        }`}
      >
        <Text
          className={`font-body-semibold text-md ${selected ? "text-on-primary" : quiet ? "text-subtle" : "text-foreground"}`}
          maxFontSizeMultiplier={1.3}
        >
          {Number(day.slice(8))}
        </Text>
      </View>
      <View className={`mt-0.5 h-1.5 w-1.5 rounded-full ${count ? "bg-primary" : ""}`} testID={count ? `dot-${day}` : undefined} />
    </Pressable>
  );
}

function MonthButton({
  label,
  disabled,
  onPress,
  icon,
  testID,
}: {
  label: string;
  disabled: boolean;
  onPress: () => void;
  icon: React.ReactNode;
  testID: string;
}) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled }}
      testID={testID}
      className={`h-11 w-11 items-center justify-center rounded-full border border-border bg-surface ${
        disabled ? "opacity-40" : "active:opacity-80"
      }`}
    >
      {icon}
    </Pressable>
  );
}
