// Logo d'un club servi par notre API (#85, ADR 0018), seulement si le serveur l'autorise
// (`team_logos`, par pays et plateforme) ; sinon, ou si l'image ne charge pas, les initiales du
// club. Toujours décoratif : le nom du club est écrit à côté et lu par les lecteurs d'écran.
import { useState } from "react";
import { Image, Text, View } from "react-native";
import { API_URL } from "@/lib/api";
import { teamCode, type FixtureSummary } from "@/lib/matches";
import { useAppConfig } from "@/lib/queries";

type Team = FixtureSummary["home"];

const SIZES = {
  sm: { box: "h-8 w-8", image: "h-7 w-7", text: "font-display text-xs", max: 1.2 },
  lg: { box: "h-14 w-14", image: "h-11 w-11", text: "font-display text-md", max: 1.4 },
} as const;

/** Adresse complète du logo, ou null si les logos sont coupés ou absents. */
export function logoUri(team: Team, enabled: boolean | undefined): string | null {
  return enabled && team.logo_url ? `${API_URL.replace(/\/$/, "")}${team.logo_url}` : null;
}

export function TeamLogo({ team, size = "sm" }: { team: Team; size?: keyof typeof SIZES }) {
  const config = useAppConfig();
  const uri = logoUri(team, config.data?.data.team_logos);
  const [failed, setFailed] = useState<string | null>(null);
  const s = SIZES[size];
  const showImage = uri !== null && failed !== uri;
  return (
    <View
      className={`${s.box} items-center justify-center rounded-full ${showImage ? "" : "border border-border bg-raised"}`}
      importantForAccessibility="no-hide-descendants"
      accessibilityElementsHidden
      testID={showImage ? `logo-${team.id}` : `initials-${team.id}`}
    >
      {showImage ? (
        <Image
          source={{ uri }}
          className={s.image}
          resizeMode="contain"
          onError={() => setFailed(uri)}
          testID={`logo-image-${team.id}`}
        />
      ) : (
        // taille plafonnée pour rester dans le cercle quand le texte est agrandi
        <Text className={`${s.text} text-foreground`} maxFontSizeMultiplier={s.max}>
          {teamCode(team.name)}
        </Text>
      )}
    </View>
  );
}
