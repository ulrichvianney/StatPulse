// @vitest-environment jsdom
// Composants du back-office : motif obligatoire, lecture seule selon le rôle, retours d'action.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Feedback, ReasonForm, useCanWrite } from "@/components/admin/ui";
import { useAdmin, type AdminMe } from "@/stores/admin";

afterEach(() => {
  cleanup();
  act(() => useAdmin.setState({ me: null, locale: "fr" }));
});

const me = (role: AdminMe["role"]): AdminMe => ({
  id: "00000000-0000-0000-0000-000000000001",
  email: `${role}@example.org`,
  role,
  csrf_token: "csrf",
  expires_at: "2026-12-26T12:00:00Z",
  idle_minutes: 30,
});

function WriteGate({ role }: { role: "operator" | "admin" }) {
  return <p>{useCanWrite(role) ? "écriture" : "lecture seule"}</p>;
}

describe("useCanWrite", () => {
  it("un viewer est en lecture seule, un opérateur ne touche pas aux actions admin", () => {
    act(() => useAdmin.setState({ me: me("viewer") }));
    const { rerender } = render(<WriteGate role="operator" />);
    expect(screen.getByText("lecture seule")).toBeTruthy();

    act(() => useAdmin.setState({ me: me("operator") }));
    rerender(<WriteGate role="operator" />);
    expect(screen.getByText("écriture")).toBeTruthy();
    rerender(<WriteGate role="admin" />);
    expect(screen.getByText("lecture seule")).toBeTruthy();

    act(() => useAdmin.setState({ me: me("admin") }));
    rerender(<WriteGate role="admin" />);
    expect(screen.getByText("écriture")).toBeTruthy();
  });

  it("sans session, rien n'est modifiable", () => {
    render(<WriteGate role="operator" />);
    expect(screen.getByText("lecture seule")).toBeTruthy();
  });
});

describe("ReasonForm", () => {
  it("exige un motif de 10 caractères avant d'envoyer, puis transmet le motif nettoyé", async () => {
    const onSubmit = vi.fn(async () => {});
    render(<ReasonForm prompt="Annuler la ligne 8" submitLabel="Annuler la ligne" onSubmit={onSubmit} onCancel={() => {}} />);
    const submit = screen.getByRole("button", { name: "Annuler la ligne" }) as HTMLButtonElement;
    const reason = screen.getByRole("textbox") as HTMLTextAreaElement;

    expect(submit.disabled).toBe(true);
    fireEvent.change(reason, { target: { value: "  court   " } });
    expect(submit.disabled).toBe(true);
    fireEvent.change(reason, { target: { value: "  Match reporté par la ligue  " } });
    expect(submit.disabled).toBe(false);
    await act(async () => {
      fireEvent.submit(submit.form!);
    });
    expect(onSubmit).toHaveBeenCalledWith("Match reporté par la ligue");
  });

  it("le bouton Annuler ferme le formulaire sans rien envoyer", () => {
    const onSubmit = vi.fn(async () => {});
    const onCancel = vi.fn();
    render(<ReasonForm prompt="Supprimer" submitLabel="Supprimer" onSubmit={onSubmit} onCancel={onCancel} />);
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(onCancel).toHaveBeenCalledOnce();
    expect(onSubmit).not.toHaveBeenCalled();
  });
});

describe("Feedback", () => {
  it("annonce un succès comme statut et un échec comme alerte", () => {
    const { rerender } = render(<Feedback message={{ ok: true, text: "Action enregistrée" }} />);
    expect(screen.getByRole("status").textContent).toBe("Action enregistrée");
    rerender(<Feedback message={{ ok: false, text: "Refusé" }} />);
    expect(screen.getByRole("alert").textContent).toBe("Refusé");
    rerender(<Feedback message={null} />);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
