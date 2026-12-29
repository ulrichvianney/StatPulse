// Page de texte (méthodologie, pages légales) : titre, introduction, sections.
import type { ReactNode } from "react";
import { Notice, PageTitle } from "./ui";

type Section = { readonly title: string; readonly body: readonly string[] };

export function TextPage({
  title,
  lead,
  sections,
  draft,
  children,
}: {
  title: string;
  lead?: string;
  sections: readonly Section[];
  draft?: string;
  children?: ReactNode;
}) {
  return (
    <article className="grid max-w-3xl gap-8">
      <PageTitle title={title} lead={lead} />
      {draft ? <Notice tone="info">{draft}</Notice> : null}
      {sections.map((s) => (
        <section key={s.title} className="grid gap-3">
          <h2 className="font-display text-2xl font-bold">{s.title}</h2>
          {s.body.map((p) => (
            <p key={p} className="text-lg leading-relaxed text-soft">
              {p}
            </p>
          ))}
        </section>
      ))}
      {children}
    </article>
  );
}
