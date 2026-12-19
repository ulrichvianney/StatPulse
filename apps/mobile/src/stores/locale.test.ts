import { expect, it } from "vitest";
import { useLocaleStore } from "./locale";

it("démarre en français et bascule entre FR et EN", () => {
  expect(useLocaleStore.getState().locale).toBe("fr");
  useLocaleStore.getState().toggleLocale();
  expect(useLocaleStore.getState().locale).toBe("en");
  useLocaleStore.getState().toggleLocale();
  expect(useLocaleStore.getState().locale).toBe("fr");
});
