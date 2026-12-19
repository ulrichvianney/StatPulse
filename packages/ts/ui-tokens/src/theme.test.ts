import { describe, expect, it } from "vitest";
import css from "../theme.css?raw";
import { colors, radii, typography } from "./index";

const px = (prefix: string, values: Record<string, number>) =>
  Object.entries(values).map(([name, value]) => [`--${prefix}-${name}`, `${value}px`]);

describe("theme.css", () => {
  it("contient exactement les tokens TypeScript", () => {
    const actual = [...css.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2]]);
    expect(Object.fromEntries(actual)).toEqual(
      Object.fromEntries([
        ...Object.entries(colors).map(([name, value]) => [`--color-${name}`, value]),
        ...px("text", typography.size),
        ...px("radius", radii),
      ]),
    );
  });
});
