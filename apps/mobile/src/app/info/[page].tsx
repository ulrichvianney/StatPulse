// Pages d'information : méthodologie, conditions, confidentialité, mentions légales. Les textes
// juridiques sont à compléter (`[À COMPLÉTER]`) avant toute publication sur les stores.
import { router, useLocalSearchParams } from "expo-router";
import { Pressable, Text } from "react-native";
import { BackIcon } from "@/components/icons";
import { Screen } from "@/components/screen";
import { EmptyState } from "@/components/states";
import { useMessages } from "@/stores/locale";

const PAGES = ["methodology", "terms", "privacy", "legal"] as const;
type Page = (typeof PAGES)[number];

export default function InfoScreen() {
  const t = useMessages();
  const { page } = useLocalSearchParams<{ page: string }>();
  const known = (PAGES as readonly string[]).includes(page) ? (page as Page) : null;
  const content = known ? t.legal[known] : null;
  return (
    <Screen>
      <Pressable
        onPress={() => (router.canGoBack() ? router.back() : router.replace("/account"))}
        accessibilityRole="button"
        accessibilityLabel={t.common.back}
        className="-ml-2.5 h-11 w-11 items-center justify-center"
      >
        <BackIcon />
      </Pressable>
      {content ? (
        <>
          <Text accessibilityRole="header" className="font-display text-3xl text-foreground">
            {content.title}
          </Text>
          {content.body.split("\n\n").map((paragraph, i) => (
            <Text key={i} className="font-body text-base text-soft">
              {paragraph}
            </Text>
          ))}
        </>
      ) : (
        <EmptyState message={t.match.notFound} />
      )}
    </Screen>
  );
}
