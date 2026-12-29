// Pages légales par pays (#97) : dispositions du pays du compte, sinon de la région de
// l'appareil, sinon la version générale seule.
import { render, screen } from "@testing-library/react-native";
import { getLocales } from "expo-localization";
import InfoScreen from "@/app/info/[page]";
import { countryProvisions, legalCountryOf } from "@/lib/legal";
import { messages } from "@/lib/messages";
import { useSessionStore } from "@/lib/session";

let mockPage = "privacy";
jest.mock("expo-router", () => ({
  router: { back: jest.fn(), canGoBack: () => true, replace: jest.fn() },
  useLocalSearchParams: () => ({ page: mockPage }),
}));
jest.mock("expo-localization", () => ({ getLocales: jest.fn(() => [{ languageCode: "fr" }]) }));

const fr = messages.fr;
const me = (country: string) => ({ id: "u", email: null, country, locale: "fr", created_at: "2026-12-01T00:00:00Z", providers: [], vip: false }) as never;

afterEach(() => {
  useSessionStore.setState({ status: "anonymous", me: null });
  jest.mocked(getLocales).mockReturnValue([{ languageCode: "fr" }] as never);
  mockPage = "privacy";
});

describe("dispositions par pays", () => {
  it("existent pour CI, SN, CM en français et en anglais, jamais pour la méthodologie", () => {
    for (const code of ["CI", "SN", "CM"]) {
      for (const p of ["terms", "privacy", "legal"] as const) {
        expect(countryProvisions(fr, p, code)?.body).toMatch(/À COMPLÉTER/);
        expect(countryProvisions(messages.en, p, code.toLowerCase())?.title).toMatch(/^Country-specific provisions: /);
      }
      expect(countryProvisions(fr, "methodology", code)).toBeNull();
    }
    expect(countryProvisions(fr, "privacy", "FR")).toBeNull();
    expect(countryProvisions(fr, "privacy", "section")).toBeNull();
    expect(countryProvisions(fr, "privacy", null)).toBeNull();
    expect(legalCountryOf("SN", "CI")).toBe("SN");
    expect(legalCountryOf(null, "ci")).toBe("CI");
    expect(legalCountryOf(undefined, "419")).toBeNull();
    expect(legalCountryOf("", "sn")).toBe("SN"); // pays du compte vide ou invalide : région de l'appareil
  });

  it("compte au Sénégal : version générale puis dispositions du Sénégal", async () => {
    useSessionStore.setState({ status: "signed", me: me("SN") });
    await render(<InfoScreen />);
    expect(screen.getByText(fr.legal.privacy.title)).toBeTruthy();
    expect(screen.getByTestId("legal-country")).toHaveTextContent("Dispositions propres au pays : Sénégal");
    expect(screen.getByText(fr.legalCountries.SN.privacy)).toBeTruthy();
  });

  it("sans compte : région de l'appareil (Cameroun) ; pays sans version : version générale seule", async () => {
    jest.mocked(getLocales).mockReturnValue([{ languageCode: "fr", regionCode: "CM" }] as never);
    mockPage = "terms";
    const { unmount } = await render(<InfoScreen />);
    expect(screen.getByTestId("legal-country")).toHaveTextContent("Dispositions propres au pays : Cameroun");
    await unmount();
    useSessionStore.setState({ status: "signed", me: me("FR") });
    await render(<InfoScreen />);
    expect(screen.getByText(fr.legal.terms.title)).toBeTruthy();
    expect(screen.queryByTestId("legal-country")).toBeNull();
  });
});
