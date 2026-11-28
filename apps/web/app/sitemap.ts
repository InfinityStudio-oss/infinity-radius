import type { MetadataRoute } from "next";
import { DOCS_CATEGORIES } from "@/content/docs";
import { PUBLIC_ROUTES, absoluteUrl } from "@/lib/site";

export default function sitemap(): MetadataRoute.Sitemap {
  const pages: MetadataRoute.Sitemap = PUBLIC_ROUTES.map((path) => ({
    url: absoluteUrl(path),
    changeFrequency: path === "/" ? "weekly" : "monthly",
    priority: path === "/" ? 1 : 0.7,
  }));

  const docs: MetadataRoute.Sitemap = DOCS_CATEGORIES.map((category) => ({
    url: absoluteUrl(`/documentation/${category.slug}`),
    changeFrequency: "monthly",
    priority: 0.5,
  }));

  return [...pages, ...docs];
}
