import { useLocaleStore } from "./locale";

it("démarre dans la langue de l'appareil (français) et bascule entre FR et EN", () => {
  expect(useLocaleStore.getState().locale).toBe("fr");
  useLocaleStore.getState().toggleLocale();
  expect(useLocaleStore.getState().locale).toBe("en");
  useLocaleStore.getState().toggleLocale();
  expect(useLocaleStore.getState().locale).toBe("fr");
});
