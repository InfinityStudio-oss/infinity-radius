import { PUBLIC_CONTACT } from "@/lib/public-contact";
import { SITE_DESCRIPTION, SITE_NAME, SITE_URL, absoluteUrl } from "@/lib/site";

/**
 * schema.org JSON-LD for the homepage: Organization, WebSite and
 * SoftwareApplication. Static, build-time content only — no user input is
 * ever interpolated, and `<` is escaped so the payload cannot close the
 * script tag.
 */
export function HomeStructuredData() {
  const graph = {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        "@id": `${SITE_URL}/#organization`,
        name: SITE_NAME,
        url: absoluteUrl("/"),
        logo: absoluteUrl("/brand/infinity-billing-mark.png"),
        email: PUBLIC_CONTACT.generalEmail,
        areaServed: "TZ",
        contactPoint: {
          "@type": "ContactPoint",
          contactType: "customer support",
          email: PUBLIC_CONTACT.supportEmail,
          areaServed: "TZ",
        },
      },
      {
        "@type": "WebSite",
        "@id": `${SITE_URL}/#website`,
        name: SITE_NAME,
        url: absoluteUrl("/"),
        inLanguage: "en-TZ",
        publisher: { "@id": `${SITE_URL}/#organization` },
      },
      {
        "@type": "SoftwareApplication",
        name: SITE_NAME,
        url: absoluteUrl("/"),
        applicationCategory: "BusinessApplication",
        operatingSystem: "Web",
        description: SITE_DESCRIPTION,
        publisher: { "@id": `${SITE_URL}/#organization` },
      },
    ],
  };

  return (
    <script
      type="application/ld+json"
      dangerouslySetInnerHTML={{ __html: JSON.stringify(graph).replace(/</g, "\\u003c") }}
    />
  );
}
