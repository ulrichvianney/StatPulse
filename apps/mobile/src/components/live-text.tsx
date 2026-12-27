// Messages qui apparaissent ou changent après une action (erreur, confirmation, valeur réglée) :
// TalkBack les lit grâce à la région live ; iOS n'en a pas, d'où l'annonce explicite à VoiceOver.
import { useEffect, useRef } from "react";
import { AccessibilityInfo, Platform, Text } from "react-native";

/**
 * Annonce `message` à VoiceOver quand il apparaît ou change (iOS seulement : sur Android, la
 * région live du texte affiché s'en charge). `initial: false` : la première valeur connue n'est
 * pas annoncée (une valeur chargée à l'ouverture de l'écran n'est pas une nouvelle), seulement
 * ses changements.
 */
export function useAnnounce(message: string | null | undefined, { initial = true } = {}): void {
  const previous = useRef<string | null | undefined>(null);
  useEffect(() => {
    const before = previous.current;
    previous.current = message;
    if (!message || message === before || Platform.OS !== "ios") return;
    if (!initial && !before) return;
    AccessibilityInfo.announceForAccessibility(message);
  }, [message, initial]);
}

/** Texte d'état lu dès qu'il paraît ; `alert` pour une erreur (lecture prioritaire). */
export function LiveText({
  children,
  className,
  alert = false,
  testID,
}: {
  children: string;
  className?: string;
  alert?: boolean;
  testID?: string;
}) {
  useAnnounce(children);
  return (
    <Text
      accessibilityLiveRegion={alert ? "assertive" : "polite"}
      accessibilityRole={alert ? "alert" : "text"}
      className={className}
      testID={testID}
    >
      {children}
    </Text>
  );
}
