// Suivre un match : alerte quand son analyse est recalculée avant le coup d'envoi. La permission
// de notification est demandée à ce moment-là (action de l'utilisateur), pas au lancement.
import { useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { queryClient } from "@/lib/query";
import { api } from "@/lib/api";
import { enablePush } from "@/lib/notifications";
import { useFollows } from "@/lib/queries";
import { useSessionStore } from "@/lib/session";
import { useLocale, useMessages } from "@/stores/locale";
import { BellIcon } from "./icons";
import { LiveText, useLiveMessage } from "./live-text";

export function FollowButton({ fixtureId }: { fixtureId: number }) {
  const t = useMessages();
  const locale = useLocale();
  const signed = useSessionStore((s) => s.status === "signed");
  const follows = useFollows();
  // relu à chaque essai, même identique (« Connectez-vous » deux fois de suite)
  const [message, setMessage, messageShown] = useLiveMessage();
  const [busy, setBusy] = useState(false);
  const following = follows.data?.fixture_ids.includes(fixtureId) ?? false;

  const toggle = async () => {
    if (!signed) return setMessage(t.follow.signIn);
    setBusy(true);
    setMessage(null);
    try {
      const params = { params: { path: { fixture_id: fixtureId } } };
      const { response } = following
        ? await api.DELETE("/v1/me/follows/{fixture_id}", params)
        : await api.PUT("/v1/me/follows/{fixture_id}", params);
      if (response.ok) {
        if (!following) {
          const push = await enablePush(locale);
          if (push === "denied") setMessage(t.account.notifications.denied);
        }
        await queryClient.invalidateQueries({ queryKey: ["me", "follows"] });
      } else setMessage(t.follow.error);
    } catch {
      setMessage(t.follow.error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <View className="gap-2">
      <Pressable
        onPress={toggle}
        disabled={busy}
        accessibilityRole="button"
        accessibilityLabel={following ? t.follow.following : t.follow.follow}
        accessibilityState={{ selected: following, busy }}
        testID="follow"
        className={`min-h-11 flex-row items-center justify-center gap-2 rounded-pill border px-4 ${
          following ? "border-primary bg-primary-soft" : "border-border-strong bg-surface"
        } ${busy ? "opacity-80" : "active:opacity-80"}`}
      >
        {busy ? (
          <ActivityIndicator size="small" color={following ? colors.primary : colors.soft} />
        ) : (
          <BellIcon size={18} color={following ? colors.primary : colors.soft} />
        )}
        <Text className={`font-body-semibold text-md ${following ? "text-primary" : "text-soft"}`}>
          {following ? t.follow.following : t.follow.follow}
        </Text>
      </Pressable>
      {message ? (
        <LiveText key={`message-${messageShown}`} className="text-center font-body text-sm text-muted">
          {message}
        </LiveText>
      ) : null}
    </View>
  );
}
