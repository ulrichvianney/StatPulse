// États explicites des écrans : chargement (squelettes), vide, erreur réseau, hors ligne.
import { useNetInfo } from "@react-native-community/netinfo";
import { useEffect, useState } from "react";
import { AccessibilityInfo, ActivityIndicator, Platform, Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { ApiError } from "@/lib/api";
import { useMessages } from "@/stores/locale";
import { OfflineIcon } from "./icons";
import { useAnnounce } from "./live-text";

/** Carte grisée à la place d'un contenu en cours de chargement. */
export function SkeletonCard({ lines = 3 }: { lines?: number }) {
  return (
    <View
      className="gap-3 rounded-card border border-border bg-surface p-4"
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      <View className="h-3 w-2/5 rounded-sm bg-raised" />
      {Array.from({ length: lines }, (_, i) => (
        <View key={i} className={`h-4 rounded-sm bg-raised ${i % 2 ? "w-3/4" : "w-full"}`} />
      ))}
    </View>
  );
}

// après ce délai, le chargement le dit (réseau lent, serveur qui tarde)
export const SLOW_AFTER_MS = 5_000;

/** Indicateur de chargement visible et lu, avec un message si cela traîne. */
export function LoadingNote() {
  const t = useMessages();
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSlow(true);
      // la région live n'existe que sur Android : annonce explicite pour iOS
      if (Platform.OS === "ios") AccessibilityInfo.announceForAccessibility(t.common.slow);
    }, SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, [t.common.slow]);
  const label = slow ? t.common.slow : t.common.loading;
  return (
    <View
      className="flex-row items-center gap-2"
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityLiveRegion="polite"
      testID="loading"
    >
      <ActivityIndicator size="small" color={colors.primary} />
      <Text className="font-body text-md text-muted">{label}</Text>
    </View>
  );
}

export function SkeletonList({ count = 3 }: { count?: number }) {
  return (
    <View className="gap-4">
      <LoadingNote />
      {Array.from({ length: count }, (_, i) => (
        <SkeletonCard key={i} />
      ))}
    </View>
  );
}

export function EmptyState({ message }: { message: string }) {
  return (
    <Text className="rounded-card border border-dashed border-border px-4 py-8 text-center font-body text-base text-muted">
      {message}
    </Text>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const t = useMessages();
  const status = error instanceof ApiError ? error.status : null;
  const message =
    status === null ? t.common.networkError : status >= 500 ? t.common.serverError : t.common.requestError;
  useAnnounce(message);
  return (
    <View className="items-center gap-3 rounded-card border border-border bg-surface px-4 py-6" accessibilityLiveRegion="polite">
      <Text className="text-center font-body text-base text-soft">
        {message}
      </Text>
      <Pressable
        onPress={onRetry}
        accessibilityRole="button"
        className="min-h-11 items-center justify-center rounded-pill bg-primary px-5 active:opacity-80"
      >
        <Text className="font-body-bold text-md text-on-primary">{t.common.retry}</Text>
      </Pressable>
    </View>
  );
}

// Chaque écran monté (onglets visités, pile) a son bandeau, mais VoiceOver n'entend la perte de
// connexion qu'une fois : le premier bandeau qui la voit l'annonce, le retour en ligne réarme.
let offlineAnnounced = false;

/** Bandeau discret quand l'appareil est hors ligne (les données du cache restent affichées). */
export function OfflineNotice() {
  const t = useMessages();
  const { isConnected } = useNetInfo();
  const offline = isConnected === false;
  useEffect(() => {
    if (!offline) {
      offlineAnnounced = false;
      return;
    }
    if (offlineAnnounced || Platform.OS !== "ios") return;
    offlineAnnounced = true;
    AccessibilityInfo.announceForAccessibility(t.common.offline);
  }, [offline, t.common.offline]);
  if (!offline) return null;
  return (
    <View
      className="flex-row items-center gap-2 rounded-md border border-border bg-surface px-3 py-2"
      accessibilityRole="alert"
      accessibilityLiveRegion="polite"
    >
      <OfflineIcon size={16} color={colors.muted} />
      <Text className="flex-1 font-body text-sm text-muted">{t.common.offline}</Text>
    </View>
  );
}
