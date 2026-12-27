// Messages qui apparaissent ou changent après une action (erreur, confirmation, valeur réglée) :
// TalkBack les lit grâce à la région live ; iOS n'en a pas, d'où l'annonce explicite à VoiceOver.
import { useCallback, useEffect, useRef, useState } from "react";
import { AccessibilityInfo, Platform, Text } from "react-native";

/**
 * Annonce `message` à VoiceOver quand il apparaît ou change (iOS seulement : sur Android, la
 * région live du texte affiché s'en charge). Une chaîne vide n'est jamais annoncée.
 *
 * `initial: false` : la première valeur qui suit `null` ou `undefined` (rien encore de chargé)
 * n'est pas annoncée, puisqu'une valeur lue à l'ouverture de l'écran n'est pas une nouvelle ;
 * seuls ses changements le sont. Passer `""` pour « chargé, rien à dire » : la valeur qui suit
 * est alors annoncée.
 */
export function useAnnounce(message: string | null | undefined, { initial = true } = {}): void {
  const previous = useRef<string | null | undefined>(null);
  useEffect(() => {
    const before = previous.current;
    previous.current = message;
    if (!message || message === before || Platform.OS !== "ios") return;
    if (!initial && before == null) return;
    AccessibilityInfo.announceForAccessibility(message);
  }, [message, initial]);
}

/**
 * Message d'état affiché après une action, avec un numéro d'affichage à passer en `key` du
 * `LiveText` : la même erreur deux fois de suite (deux envois refusés) est relue, alors que
 * React ne rendrait rien de nouveau pour une valeur inchangée.
 */
export function useLiveMessage(): [string | null, (message: string | null) => void, number] {
  const [state, setState] = useState<{ message: string | null; shown: number }>({ message: null, shown: 0 });
  const show = useCallback(
    (message: string | null) => setState((s) => ({ message, shown: message ? s.shown + 1 : s.shown })),
    [],
  );
  return [state.message, show, state.shown];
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
