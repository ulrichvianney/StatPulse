// Abonnement VIP (maquette `Vip`). Formules et prix lus depuis RevenueCat (aucun prix en dur) ;
// après achat ou restauration, les droits sont relus sur le serveur (`/v1/me`), qui décide.
// Sans clé RevenueCat (développement), l'écran l'indique et ne propose aucun achat.
import { Link, router } from "expo-router";
import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { CheckIcon, CloseIcon, StarIcon } from "@/components/icons";
import { LiveText } from "@/components/live-text";
import { Screen } from "@/components/screen";
import { LoadingNote, SkeletonCard } from "@/components/states";
import { fill } from "@/lib/messages";
import { ensureConfigured, loadPlans, type Plan, type PlanType, purchase, restore, revenueCatKey } from "@/lib/purchases";
import { useSessionStore } from "@/lib/session";
import { useMessages } from "@/stores/locale";

// pas d'« alertes » tant que les notifications push réelles ne sont pas vérifiées (phase 5, étape 0)
const PERKS = ["all", "absences", "why"] as const;

type Load = { state: "loading" } | { state: "ready"; plans: Plan[] } | { state: "error" };

type Notice = "pending" | "error" | "restored" | "restorePending" | "nothingToRestore";

export default function VipScreen() {
  const t = useMessages();
  const status = useSessionStore((s) => s.status);
  const me = useSessionStore((s) => s.me);
  const userId = me?.id ?? null;
  const configured = Boolean(revenueCatKey());
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [selected, setSelected] = useState<PlanType>("MONTHLY");
  const [busy, setBusy] = useState(false);
  // issue de la dernière action, chacune avec son testID (vip-message-<kind>) pour les tests
  const [message, setMessage] = useState<Notice | null>(null);

  useEffect(() => {
    if (!configured || !userId) return;
    let alive = true;
    ensureConfigured(userId)
      .then(() => loadPlans())
      .then((plans) => {
        if (!alive) return;
        setLoad({ state: "ready", plans });
        if (plans.length && !plans.some((p) => p.type === "MONTHLY")) setSelected(plans[0].type);
      })
      .catch(() => alive && setLoad({ state: "error" }));
    return () => {
      alive = false;
    };
  }, [configured, userId]);

  const plans = load.state === "ready" ? load.plans : [];
  const plan = plans.find((p) => p.type === selected);

  const buy = async () => {
    if (!plan) return;
    setBusy(true);
    setMessage(null);
    const outcome = await purchase(plan);
    setBusy(false);
    // « vip » : le bloc « abonnement actif » s'affiche déjà
    if (outcome === "pending") setMessage("pending");
    else if (outcome === "error") setMessage("error");
  };

  const restoreAll = async () => {
    setBusy(true);
    setMessage(null);
    const outcome = await restore();
    setBusy(false);
    setMessage(
      outcome === "vip" ? "restored" : outcome === "pending" ? "restorePending" : outcome === "none" ? "nothingToRestore" : "error",
    );
  };

  return (
    <Screen edges={["top", "bottom"]}>
      <View className="flex-row justify-end">
        <Pressable
          onPress={() => (router.canGoBack() ? router.back() : router.replace("/"))}
          accessibilityRole="button"
          accessibilityLabel={t.common.close}
          testID="vip-close"
          className="-mr-2.5 h-11 w-11 items-center justify-center"
        >
          <CloseIcon />
        </Pressable>
      </View>
      <View className="gap-3">
        <View className="h-12 w-12 items-center justify-center rounded-md bg-primary-soft">
          <StarIcon color={colors.primary} />
        </View>
        <Text accessibilityRole="header" className="font-display text-4xl text-foreground">
          {t.vip.subtitle}
        </Text>
        <Text className="font-body text-base text-soft">{t.vip.scope}</Text>
      </View>
      <View className="gap-3">
        {PERKS.map((k) => (
          <View key={k} className="flex-row gap-3">
            <View className="mt-0.5 h-6 w-6 items-center justify-center rounded-full bg-primary-soft">
              <CheckIcon size={14} color={colors.primary} />
            </View>
            <View className="flex-1">
              <Text className="font-body-semibold text-base text-foreground">{t.vip.perks[k].title}</Text>
              <Text className="font-body text-sm text-muted">{t.vip.perks[k].detail}</Text>
            </View>
          </View>
        ))}
      </View>

      {me?.vip ? (
        <Text testID="vip-active" className="rounded-md bg-primary-soft px-3 py-3 font-body-semibold text-md text-primary">
          {t.vip.active}
        </Text>
      ) : !configured ? (
        <Text testID="vip-unavailable" className="rounded-md border border-border px-3 py-3 font-body text-md text-muted">
          {t.vip.unavailable}
        </Text>
      ) : status !== "signed" ? (
        <View className="gap-3 rounded-card border border-border bg-surface p-4">
          <Text className="font-body text-md text-soft">{t.vip.signIn}</Text>
          <Link href="/account" asChild>
            <Pressable accessibilityRole="button" className="min-h-12 items-center justify-center rounded-pill bg-primary">
              <Text className="font-body-bold text-base text-on-primary">{t.vip.signInButton}</Text>
            </Pressable>
          </Link>
        </View>
      ) : !userId ? (
        // session reprise hors ligne : compte pas encore relu
        <Text className="font-body text-md text-warning">{t.vip.loadError}</Text>
      ) : load.state === "loading" ? (
        <View className="gap-3">
          <LoadingNote />
          <SkeletonCard lines={3} />
        </View>
      ) : load.state === "error" ? (
        <Text className="font-body text-md text-warning">{t.vip.loadError}</Text>
      ) : plans.length === 0 ? (
        <Text className="font-body text-md text-muted">{t.vip.noOffer}</Text>
      ) : (
        <View className="gap-3" accessibilityRole="radiogroup">
          {plans.map((p) => {
            const active = p.type === selected;
            return (
              <Pressable
                key={p.type}
                onPress={() => setSelected(p.type)}
                accessibilityRole="radio"
                accessibilityState={{ checked: active }}
                testID={`vip-plan-${p.type}`}
                className={`min-h-16 flex-row items-center justify-between rounded-card border px-4 py-3 ${
                  active ? "border-primary bg-primary-selected" : "border-border bg-surface"
                }`}
              >
                <View>
                  <Text className="font-body-semibold text-base text-foreground">{t.vip.plans[p.type].name}</Text>
                  <Text className="font-body text-sm text-muted">{t.vip.plans[p.type].note}</Text>
                </View>
                <Text className="font-display-semibold text-lg text-foreground">
                  {p.price} {t.vip.plans[p.type].period}
                </Text>
              </Pressable>
            );
          })}
          <Pressable
            onPress={buy}
            disabled={busy || !plan}
            accessibilityRole="button"
            testID="vip-buy"
            accessibilityLabel={fill(t.vip.continue, { plan: t.vip.plans[selected].name })}
            accessibilityState={{ busy, disabled: busy || !plan }}
            className={`min-h-13 flex-row items-center justify-center gap-2 rounded-pill bg-primary ${busy ? "opacity-80" : "active:opacity-80"}`}
          >
            {busy ? <ActivityIndicator size="small" color={colors.onPrimary} /> : null}
            <Text className="font-body-bold text-base text-on-primary">
              {fill(t.vip.continue, { plan: t.vip.plans[selected].name })}
            </Text>
          </Pressable>
        </View>
      )}

      {message ? (
        <LiveText className="font-body text-md text-soft" testID={`vip-message-${message}`}>
          {t.vip[message]}
        </LiveText>
      ) : null}
      <View className="flex-row flex-wrap justify-center gap-x-6">
        {configured && status === "signed" && !me?.vip && load.state === "ready" ? (
          <Pressable
            onPress={restoreAll}
            disabled={busy}
            accessibilityRole="button"
            testID="vip-restore"
            accessibilityLabel={t.vip.restore}
            accessibilityState={{ busy }}
            className="min-h-11 flex-row items-center justify-center gap-2"
          >
            {busy ? <ActivityIndicator size="small" color={colors.soft} /> : null}
            <Text className="font-body-semibold text-md text-soft">{t.vip.restore}</Text>
          </Pressable>
        ) : null}
        <Link href="/track-record" asChild>
          <Pressable accessibilityRole="link" className="min-h-11 justify-center">
            <Text className="font-body-semibold text-md text-primary">{t.vip.trackRecord}</Text>
          </Pressable>
        </Link>
      </View>
      <Text className="font-body text-xs text-faint">{t.vip.legal}</Text>
      <View className="flex-row flex-wrap justify-center gap-x-6">
        <Link href={{ pathname: "/info/[page]", params: { page: "terms" } }} asChild>
          <Pressable accessibilityRole="link" className="min-h-11 justify-center">
            <Text className="font-body text-sm text-muted underline">{t.vip.terms}</Text>
          </Pressable>
        </Link>
        <Link href={{ pathname: "/info/[page]", params: { page: "privacy" } }} asChild>
          <Pressable accessibilityRole="link" className="min-h-11 justify-center">
            <Text className="font-body text-sm text-muted underline">{t.vip.privacy}</Text>
          </Pressable>
        </Link>
      </View>
    </Screen>
  );
}
