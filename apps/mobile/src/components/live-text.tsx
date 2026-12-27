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
 * Message d'état affiché après une action, avec un numéro d'affichage à mettre dans la `key` du
 * `LiveText` (préfixée, ex. `error-${n}`, pour ne jamais croiser celle d'un message voisin).
 * Le numéro n'avance que si le même message revient (deux envois refusés) : le texte est alors
 * remonté et relu, alors que React ne rendrait rien de nouveau. Un message différent garde le
 * même `LiveText` et n'en change que le texte, ce que TalkBack lit le plus sûrement.
 */
export function useLiveMessage(): [string | null, (message: string | null) => void, number] {
  const [state, setState] = useState<{ message: string | null; last: string | null; shown: number }>({
    message: null,
    last: null,
    shown: 0,
  });
  const show = useCallback(
    (message: string | null) =>
      setState((s) =>
        message ? { message, last: message, shown: message === s.last ? s.shown + 1 : s.shown } : { ...s, message: null },
      ),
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
