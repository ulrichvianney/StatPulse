import { describe, expect, it } from "vitest";
import css from "../theme.css?raw";
import { colors, fonts, radii, typography } from "./index";

const kebab = (name: string) => name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
const vars = (prefix: string, values: Record<string, string | number>, unit = "") =>
  Object.entries(values).map(([name, value]) => [`--${prefix}-${kebab(name)}`, `${value}${unit}`]);

describe("theme.css", () => {
  it("contient exactement les tokens TypeScript", () => {
    const actual = [...css.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2]]);
    expect(Object.fromEntries(actual)).toEqual(
      Object.fromEntries([
        ...vars("color", colors),
        ...vars("font", fonts),
        ...vars("text", typography.size, "px"),
        ...vars("radius", radii, "px"),
      ]),
    );
  });
});
