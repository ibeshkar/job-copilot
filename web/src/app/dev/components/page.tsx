// What: a gallery of every reusable building block, with sample data.
// Why: to eyeball components in both colour schemes and at narrow widths while building pages.
// Only in development: the production build answers 404 here (and src/proxy.ts keeps /dev
// behind sign-in outside development).

import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Gallery } from "./Gallery";

export const metadata: Metadata = { title: "Component gallery" };

export default function ComponentGalleryPage() {
  if (process.env.NODE_ENV !== "development") notFound();
  return <Gallery />;
}
