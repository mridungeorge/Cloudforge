import type { MetadataRoute } from "next";

/** Only the landing page and sign-in are public; every design page is private to its members. */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: ["/$", "/signin"],
      disallow: ["/p/", "/ai/", "/members/", "/projects", "/account", "/ops", "/reset", "/api/"],
    },
  };
}
