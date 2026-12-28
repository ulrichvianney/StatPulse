// Barre des jours, calendrier et logos des clubs (#85). Les logos ne s'affichent que si le
// serveur l'autorise ; sinon, ou si l'image ne charge pas, les initiales du club.
import { fireEvent, render, screen } from "@testing-library/react-native";
import { AccessibilityInfo, Platform } from "react-native";
import MatchesScreen from "@/app/(tabs)/index";
import { CalendarSheet, calendarRange } from "@/components/calendar-sheet";
import { DayStrip } from "@/components/day-strip";
import { TeamLogo } from "@/components/team-logo";
import { API_URL } from "@/lib/api";
import { useAppConfig, useFixtureDays, useFixtures } from "@/lib/queries";
import { useMetaStore } from "@/stores/meta";

jest.mock("expo-router", () => ({
  Link: ({ children }: { children: React.ReactNode }) => children,
  router: { push: jest.fn(), back: jest.fn() },
}));
jest.mock("@/lib/queries", () => ({
  useAppConfig: jest.fn(),
  useFixtureDays: jest.fn(),
  useFixtures: jest.fn(() => ({ isPending: false, isError: false, isRefetching: false, data: { data: [] }, refetch: jest.fn() })),
}));

const config = (team_logos: boolean) => ({ data: { data: { official_lineups: false, team_logos } } });
const arsenal = { id: 1, name: "Arsenal", logo_url: "/v1/teams/1/logo?v=0123456789ab" };

describe("logo du club", () => {
  it("initiales tant que le serveur n'autorise pas les logos", async () => {
    jest.mocked(useAppConfig).mockReturnValue(config(false) as never);
    await render(<TeamLogo team={arsenal} />);
    expect(screen.getByText("ARS", { includeHiddenElements: true })).toBeTruthy();
    expect(screen.queryByTestId("logo-image-1", { includeHiddenElements: true })).toBeNull();
  });

  it("logo servi par notre API, puis initiales si l'image ne charge pas", async () => {
    jest.mocked(useAppConfig).mockReturnValue(config(true) as never);
    await render(<TeamLogo team={arsenal} size="lg" />);
    const image = screen.getByTestId("logo-image-1", { includeHiddenElements: true });
    expect(image.props.source).toEqual({ uri: `${API_URL.replace(/\/$/, "")}/v1/teams/1/logo?v=0123456789ab` });
    await fireEvent(image, "error");
    expect(screen.getByText("ARS", { includeHiddenElements: true })).toBeTruthy();
  });

  it("équipe sans logo : initiales, même si les logos sont autorisés", async () => {
    jest.mocked(useAppConfig).mockReturnValue(config(true) as never);
    await render(<TeamLogo team={{ id: 2, name: "Chelsea", logo_url: null }} />);
    expect(screen.getByTestId("initials-2", { includeHiddenElements: true })).toBeTruthy();
  });
});

describe("barre des jours", () => {
  it("deux semaines autour d'aujourd'hui, jours lus en entier", async () => {
    const onSelect = jest.fn();
    const onOpenCalendar = jest.fn();
    await render(<DayStrip day="2026-12-27" today="2026-12-27" onSelect={onSelect} onOpenCalendar={onOpenCalendar} />);
    // chaque jour est un onglet de la barre (« …, onglet, sélectionné »)
    expect(screen.getByTestId("day-strip").props).toMatchObject({ accessibilityRole: "tablist", accessibilityLabel: "Jours" });
    expect(screen.getAllByRole("tab", { name: /décembre|janvier/ })).toHaveLength(15);
    const today = screen.getByRole("tab", { name: "Aujourd'hui, dimanche 27 décembre" });
    expect(today.props.accessibilityState).toMatchObject({ selected: true });
    await fireEvent.press(screen.getByRole("tab", { name: "Demain, lundi 28 décembre" }));
    expect(onSelect).toHaveBeenCalledWith("2026-12-28");
    await fireEvent.press(screen.getByRole("button", { name: "Choisir une date dans le calendrier" }));
    expect(onOpenCalendar).toHaveBeenCalled();
  });

  it("un jour choisi loin dans le calendrier devient le centre de la barre", async () => {
    await render(<DayStrip day="2027-02-14" today="2026-12-27" onSelect={jest.fn()} onOpenCalendar={jest.fn()} />);
    expect(screen.getByTestId("day-2027-02-07")).toBeTruthy();
    expect(screen.getByTestId("day-2027-02-21")).toBeTruthy();
    expect(screen.queryByTestId("day-2026-12-27")).toBeNull();
  });

  it("toucher un jour de la barre ne la décale pas ; elle ne change que si le jour choisi en sort", async () => {
    const props = { today: "2026-12-27", onSelect: jest.fn(), onOpenCalendar: jest.fn() };
    const { rerender } = await render(<DayStrip day="2027-02-14" {...props} />);
    await rerender(<DayStrip day="2027-02-20" {...props} />);
    expect(screen.getByTestId("day-2027-02-07")).toBeTruthy();
    expect(screen.queryByTestId("day-2027-02-22")).toBeNull();
    expect(screen.getByTestId("day-2027-02-20").props.accessibilityState).toMatchObject({ selected: true });
    // jour choisi hors de la barre (calendrier) : nouvelle barre autour de lui
    await rerender(<DayStrip day="2027-03-10" {...props} />);
    expect(screen.getByTestId("day-2027-03-03")).toBeTruthy();
    expect(screen.queryByTestId("day-2027-02-20")).toBeNull();
    // retour à aujourd'hui
    await rerender(<DayStrip day="2026-12-27" {...props} />);
    expect(screen.getByTestId("day-2026-12-20")).toBeTruthy();
    expect(screen.getByTestId("day-2027-01-03")).toBeTruthy();
  });

  it("passage à minuit : la barre se recentre sur le nouvel aujourd'hui", async () => {
    const props = { onSelect: jest.fn(), onOpenCalendar: jest.fn() };
    const { rerender } = await render(<DayStrip day="2026-12-27" today="2026-12-27" {...props} />);
    // un seul jour d'écart : le jour choisi reste dans l'ancienne barre, qui ne suffit donc pas
    await rerender(<DayStrip day="2026-12-28" today="2026-12-28" {...props} />);
    expect(screen.getByRole("tab", { name: "Aujourd'hui, lundi 28 décembre" })).toBeTruthy();
    expect(screen.getByTestId("day-2027-01-04")).toBeTruthy();
    expect(screen.queryByTestId("day-2026-12-20")).toBeNull();
  });
});

describe("calendrier", () => {
  beforeEach(() => {
    jest.mocked(useFixtureDays).mockReturnValue({
      isSuccess: true,
      data: { data: [{ day: "2026-12-27", count: 12 }, { day: "2026-12-28", count: 1 }] },
    } as never);
  });

  it("jours avec matchs marqués et lus avec leur nombre de matchs", async () => {
    const onSelect = jest.fn();
    const onClose = jest.fn();
    await render(<CalendarSheet visible day="2026-12-27" today="2026-12-27" onSelect={onSelect} onClose={onClose} />);
    expect(screen.getByText("Décembre 2026")).toBeTruthy();
    expect(jest.mocked(useFixtureDays)).toHaveBeenLastCalledWith("2026-12", true);
    const chosen = screen.getByRole("button", { name: "Aujourd'hui, dimanche 27 décembre, 12 matchs" });
    expect(chosen.props.accessibilityState).toMatchObject({ selected: true });
    expect(screen.getByRole("button", { name: "Lundi 28 décembre, 1 match" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Mardi 1 décembre, aucun match" })).toBeTruthy();
    expect(screen.getByTestId("dot-2026-12-27")).toBeTruthy();
    expect(screen.queryByTestId("dot-2026-12-01")).toBeNull();

    await fireEvent.press(screen.getByRole("button", { name: "Lundi 28 décembre, 1 match" }));
    expect(onSelect).toHaveBeenCalledWith("2026-12-28");
    expect(onClose).toHaveBeenCalled();
  });

  it("mois suivant et précédent, dans la plage permise", async () => {
    await render(<CalendarSheet visible day="2026-12-27" today="2026-12-27" onSelect={jest.fn()} onClose={jest.fn()} />);
    await fireEvent.press(screen.getByRole("button", { name: "Mois suivant" }));
    expect(screen.getByText("Janvier 2027")).toBeTruthy();
    expect(jest.mocked(useFixtureDays)).toHaveBeenLastCalledWith("2027-01", true);
    expect(calendarRange("2026-12-27")).toEqual({ min: "2025-12", max: "2027-03" });
  });

  it("au bout de la plage, le bouton est désactivé", async () => {
    await render(<CalendarSheet visible day="2025-12-10" today="2026-12-27" onSelect={jest.fn()} onClose={jest.fn()} />);
    const previous = screen.getByRole("button", { name: "Mois précédent" });
    expect(previous.props.accessibilityState).toMatchObject({ disabled: true });
  });

  it("jours encore inconnus : la phrase lue n'invente pas de nombre", async () => {
    jest.mocked(useFixtureDays).mockReturnValue({ isSuccess: false, data: undefined } as never);
    await render(<CalendarSheet visible day="2026-12-27" today="2026-12-27" onSelect={jest.fn()} onClose={jest.fn()} />);
    expect(screen.getByRole("button", { name: "Aujourd'hui, dimanche 27 décembre" })).toBeTruthy();
  });

  it("iOS : le nouveau mois est annoncé à VoiceOver, pas celui de l'ouverture", async () => {
    expect(Platform.OS).toBe("ios"); // préréglage jest-expo
    const announce = jest.spyOn(AccessibilityInfo, "announceForAccessibility").mockImplementation(() => undefined);
    announce.mockClear();
    try {
      await render(<CalendarSheet visible day="2026-12-27" today="2026-12-27" onSelect={jest.fn()} onClose={jest.fn()} />);
      expect(announce).not.toHaveBeenCalled();
      await fireEvent.press(screen.getByRole("button", { name: "Mois précédent" }));
      expect(announce).toHaveBeenCalledTimes(1);
      expect(announce).toHaveBeenCalledWith("Novembre 2026");
    } finally {
      announce.mockRestore();
    }
  });
});

describe("écran des matchs", () => {
  beforeEach(() => {
    useMetaStore.setState({ mode: "demo", now: "2025-01-15T12:00:00Z", hydrated: true });
    jest.mocked(useAppConfig).mockReturnValue(config(true) as never);
    jest.mocked(useFixtureDays).mockReturnValue({ isSuccess: true, data: { data: [{ day: "2025-02-08", count: 3 }] } } as never);
  });

  it("un jour choisi dans la barre puis dans le calendrier est demandé à l'API", async () => {
    await render(<MatchesScreen />);
    expect(useFixtures).toHaveBeenLastCalledWith("2025-01-15", true);
    await fireEvent.press(screen.getByRole("tab", { name: "Demain, jeudi 16 janvier" }));
    expect(useFixtures).toHaveBeenLastCalledWith("2025-01-16", true);
    expect(screen.getByText(/Demain · /)).toBeTruthy();

    await fireEvent.press(screen.getByRole("button", { name: "Choisir une date dans le calendrier" }));
    await fireEvent.press(screen.getByRole("button", { name: "Mois suivant" }));
    await fireEvent.press(screen.getByRole("button", { name: "Samedi 8 février, 3 matchs" }));
    expect(useFixtures).toHaveBeenLastCalledWith("2025-02-08", true);
    expect(screen.queryByTestId("calendar")).toBeNull();
    expect(screen.getByTestId("day-2025-02-08").props.accessibilityState).toMatchObject({ selected: true });

    await fireEvent.press(screen.getByRole("button", { name: "Revenir à aujourd'hui" }));
    expect(useFixtures).toHaveBeenLastCalledWith("2025-01-15", true);
    expect(screen.queryByRole("button", { name: "Revenir à aujourd'hui" })).toBeNull();
  });
});
