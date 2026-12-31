// Éléments de formulaire partagés (Compte, Donner un avis) : champ libellé, bouton avec état
// d'envoi, case à cocher accessible.
import { ActivityIndicator, Pressable, Text, TextInput, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { CheckIcon } from "@/components/icons";

export function Field({
  label,
  hint,
  ...props
}: React.ComponentProps<typeof TextInput> & { label: string; hint?: string }) {
  // libellé et consigne portés par le champ : leur texte visible est masqué aux lecteurs d'écran,
  // sinon TalkBack les lit deux fois (« E-mail », puis « E-mail, zone de modification »)
  return (
    <View className="gap-1.5">
      <Text className="font-body-semibold text-md text-soft" importantForAccessibility="no" accessibilityElementsHidden>
        {label}
      </Text>
      <TextInput
        accessibilityLabel={label}
        accessibilityHint={hint}
        placeholderTextColor={colors.subtle}
        className="min-h-12 rounded-md border border-border bg-raised px-3 font-body text-base text-foreground"
        {...props}
      />
      {hint ? (
        <Text className="font-body text-xs text-faint" importantForAccessibility="no" accessibilityElementsHidden>
          {hint}
        </Text>
      ) : null}
    </View>
  );
}

export function Button({
  label,
  onPress,
  busy,
  disabled,
  variant = "primary",
  testID,
}: {
  label: string;
  onPress: () => void;
  busy?: boolean;
  /** inactif sans indicateur (pendant une autre action) */
  disabled?: boolean;
  variant?: "primary" | "secondary" | "danger";
  testID?: string;
}) {
  const style = {
    primary: "bg-primary",
    secondary: "border border-border-strong bg-surface",
    danger: "border border-danger bg-surface",
  }[variant];
  const text = { primary: "text-on-primary", secondary: "text-foreground", danger: "text-danger" }[variant];
  const off = !!busy || !!disabled;
  return (
    <Pressable
      onPress={onPress}
      disabled={off}
      testID={testID}
      accessibilityRole="button"
      // libellé explicite : sans lui, TalkBack n'annonce que « occupé » pendant l'envoi
      accessibilityLabel={label}
      accessibilityState={{ disabled: off, busy: !!busy }}
      className={`min-h-12 flex-row items-center justify-center gap-2 rounded-pill px-5 ${style} ${off ? "opacity-80" : "active:opacity-80"}`}
    >
      {busy ? <ActivityIndicator size="small" color={variant === "primary" ? colors.onPrimary : colors.foreground} testID={testID ? `${testID}-busy` : undefined} /> : null}
      <Text className={`font-body-bold text-base ${text}`}>{label}</Text>
    </Pressable>
  );
}

export function Checkbox({
  label,
  hint,
  checked,
  disabled = false,
  onChange,
  testID,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
  testID?: string;
}) {
  return (
    <Pressable
      onPress={() => onChange(!checked)}
      disabled={disabled}
      testID={testID}
      accessibilityRole="checkbox"
      accessibilityState={{ checked, disabled }}
      accessibilityLabel={label}
      accessibilityHint={hint}
      className={`min-h-12 flex-row items-start gap-3 py-1 ${disabled ? "opacity-80" : ""}`}
    >
      <View className={`mt-0.5 h-6 w-6 items-center justify-center rounded-bar border-2 ${checked ? "border-primary bg-primary" : "border-border-strong bg-surface"}`}>
        {checked ? <CheckIcon size={16} color={colors.onPrimary} strokeWidth={3} /> : null}
      </View>
      <View className="flex-1 gap-0.5">
        <Text className="font-body-semibold text-md text-foreground">{label}</Text>
        {hint ? <Text className="font-body text-sm text-muted">{hint}</Text> : null}
      </View>
    </Pressable>
  );
}
