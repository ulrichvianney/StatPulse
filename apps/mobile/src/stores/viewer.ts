import { create } from "zustand";
import { queryClient } from "@/lib/query";

/**
 * Lecteur courant : « anon », ou compte et droit VIP relus du serveur. Il fait partie de la clé
 * des requêtes dont le contenu est masqué selon le lecteur ; en changer oublie ce contenu.
 */
export const VIEWER_ROOTS = new Set(["fixtures", "fixture", "prediction"]);

export const useViewerStore = create<{ viewer: string }>()(() => ({ viewer: "anon" }));

export function setViewer(viewer: string) {
  if (useViewerStore.getState().viewer === viewer) return;
  queryClient.removeQueries({ predicate: (q) => VIEWER_ROOTS.has(String(q.queryKey[0])) });
  useViewerStore.setState({ viewer });
}

export const useViewer = () => useViewerStore((s) => s.viewer);
