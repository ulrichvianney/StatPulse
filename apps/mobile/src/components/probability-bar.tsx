// Barre 1N2 en 3 segments, lue par les lecteurs d'écran :
// « Arsenal 52 %, nul 25 %, Chelsea 23 % ». `decorative` : la barre est cachée aux lecteurs
// d'écran, quand le libellé de l'élément qui la contient (carte d'un match) dit déjà tout.
import { View } from "react-native";
import { percent } from "@/lib/format";
import { fill } from "@/lib/messages";
import { useLocale, useMessages } from "@/stores/locale";

export type OneXTwo = { home: number; draw: number; away: number };

export function probabilitiesLabel(
  template: string,
  home: string,
  away: string,
  p: OneXTwo,
  locale: "fr" | "en",
): string {
  return fill(template, {
    home,
    away,
    pHome: percent(p.home, locale),
    pDraw: percent(p.draw, locale),
    pAway: percent(p.away, locale),
  });
}

// Largeurs en pas de 1 % : classes Tailwind arbitraires générées à la compilation.
const WIDTHS = Array.from({ length: 101 }, (_, i) => `w-[${i}%]`);
export const widthClass = (p: number) =>
  WIDTHS[Number.isFinite(p) ? Math.max(0, Math.min(100, Math.round(p * 100))) : 0];

export function ProbabilityBar({
  p,
  home,
  away,
  decorative = false,
}: {
  p: OneXTwo;
  home: string;
  away: string;
  decorative?: boolean;
}) {
  const t = useMessages();
  const locale = useLocale();
  const a11y = decorative
    ? ({ importantForAccessibility: "no-hide-descendants", accessibilityElementsHidden: true } as const)
    : ({
        accessible: true,
        accessibilityRole: "image",
        accessibilityLabel: probabilitiesLabel(t.matches.probabilitiesLabel, home, away, p, locale),
      } as const);
  return (
    <View className="h-2 flex-row gap-0.5 overflow-hidden rounded-bar" {...a11y}>
      <View className={`bg-home ${widthClass(p.home)}`} />
      <View className={`bg-draw ${widthClass(p.draw)}`} />
      {/* dernier segment : le reste de la barre (arrondis et espaces entre segments) */}
      <View className="flex-1 bg-away" />
    </View>
  );
}
