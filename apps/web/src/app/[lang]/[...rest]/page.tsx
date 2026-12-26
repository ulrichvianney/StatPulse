import { notFound } from "next/navigation";

// Toute adresse inconnue sous /fr ou /en : page 404 du site (en-tête, pied de page, mentions),
// pas la page par défaut de Next.
export default function UnknownPage() {
  notFound();
}
