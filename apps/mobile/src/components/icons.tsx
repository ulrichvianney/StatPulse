// Icônes à traits (stroke 2), jamais d'emoji (DESIGN.md). Décoratives par défaut : le libellé
// accessible est porté par le bouton ou le texte voisin.
import Svg, { Circle, Path, Rect } from "react-native-svg";
import { colors } from "@statpulse/ui-tokens";

type IconProps = { size?: number; color?: string; strokeWidth?: number };

function Base({
  size = 22,
  color = colors.foreground,
  strokeWidth = 2,
  children,
}: IconProps & { children: React.ReactNode }) {
  return (
    <Svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      accessible={false}
      importantForAccessibility="no-hide-descendants"
    >
      {children}
    </Svg>
  );
}

export const PulseIcon = (p: IconProps) => (
  <Base {...p} strokeWidth={p.strokeWidth ?? 2.2}>
    <Path d="M3 12h4l3-8 4 16 3-8h4" />
  </Base>
);
export const ClockIcon = (p: IconProps) => (
  <Base {...p}>
    <Circle cx={12} cy={12} r={9} />
    <Path d="M12 7v5l3 2" />
  </Base>
);
export const LockIcon = (p: IconProps) => (
  <Base {...p}>
    <Rect x={5} y={11} width={14} height={10} rx={2} />
    <Path d="M8 11V7a4 4 0 0 1 8 0v4" />
  </Base>
);
export const BackIcon = (p: IconProps) => (
  <Base {...p}>
    <Path d="M15 5l-7 7 7 7" />
  </Base>
);
export const ForwardIcon = (p: IconProps) => (
  <Base {...p}>
    <Path d="M9 5l7 7-7 7" />
  </Base>
);
export const CalendarIcon = (p: IconProps) => (
  <Base {...p}>
    <Rect x={3.5} y={5} width={17} height={15.5} rx={2.5} />
    <Path d="M3.5 10h17M8 3v4M16 3v4" />
  </Base>
);
export const CloseIcon = (p: IconProps) => (
  <Base {...p}>
    <Path d="M6 6l12 12M18 6L6 18" />
  </Base>
);
export const MatchesIcon = (p: IconProps) => (
  <Base {...p}>
    <Circle cx={12} cy={12} r={9} />
    <Path d="M12 3v4M12 17v4M3 12h4M17 12h4" />
  </Base>
);
export const ChartIcon = (p: IconProps) => (
  <Base {...p}>
    <Path d="M4 19V5M4 19h16M8 15l4-4 3 3 5-6" />
  </Base>
);
export const UserIcon = (p: IconProps) => (
  <Base {...p}>
    <Circle cx={12} cy={8} r={4} />
    <Path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" />
  </Base>
);
export const StarIcon = (p: IconProps) => (
  <Base {...p}>
    <Path d="M12 3l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.4 6.8 19.1l1-5.8L3.5 9.2l5.9-.9z" />
  </Base>
);
export const CheckIcon = (p: IconProps) => (
  <Base {...p} strokeWidth={p.strokeWidth ?? 3}>
    <Path d="M5 12l5 5 9-10" />
  </Base>
);
export const OfflineIcon = (p: IconProps) => (
  <Base {...p}>
    <Path d="M2 2l20 20M8.5 16.5a5 5 0 0 1 7 0M5 13a10 10 0 0 1 5-2.8M19 13a10 10 0 0 0-2.4-1.7M12 20h.01" />
  </Base>
);
export const BellIcon = (p: IconProps) => (
  <Base {...p}>
    <Path d="M6 8a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 21h4" />
  </Base>
);
