import { defineConfig } from "vitest/config";

// Sans `css: true`, Vitest remplace le contenu des fichiers CSS par du vide.
export default defineConfig({ test: { css: true } });
