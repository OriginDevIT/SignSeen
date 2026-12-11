import type { NextConfig } from "next";

/**
 * Security headers for every frontend response.
 *
 * Framing is denied everywhere except `/embed/*`: the embedded
 * signing ceremony must stay frameable by https host pages (http
 * localhost stays allowed for development), while every other page -
 * dashboard, signing links, auth - refuses framing outright, in both
 * the CSP `frame-ancestors` directive and the legacy
 * `X-Frame-Options` header.
 *
 * The CSP allows, beyond `'self'`:
 * - the configured API origin (`NEXT_PUBLIC_API_URL`, the same value
 *   the browser client calls) for `connect-src` and `img-src`
 *   (document page and field images are served by the API);
 * - the support chat widget (`https://*.leadconnectorhq.com`: the
 *   loader script is served from `widgets.leadconnectorhq.com` and
 *   the widget talks to sibling service hosts) for script, style,
 *   image, font, frame, and connect (https and wss);
 * - Google sign-in (`https://accounts.google.com`) for script,
 *   style, frame, and connect;
 * - Stripe (`https://checkout.stripe.com`,
 *   `https://billing.stripe.com`) in `form-action`, so checkout and
 *   billing-portal redirects keep working;
 * - `data:` and `blob:` images, which the ceremony needs for the
 *   signature pad, the witness photo preview, and fetched page
 *   images;
 * - `'unsafe-inline'` scripts and styles, which the Next.js runtime
 *   (inline flight data) and the inline-style UI require. Development
 *   also gets `'unsafe-eval'` and `ws:` for hot reload; production
 *   does not.
 *
 * `frontend/vercel.json` mirrors these headers for the Vercel
 * deployment shape. Its CSP is a superset of this one where the
 * configured API origin is concerned (a static file cannot name it),
 * so where both policies apply the effective policy is this one.
 */

const isDev = process.env.NODE_ENV === "development";

/** The configured API origin, matching `frontend/lib/api.ts`. */
function apiOrigin(): string {
  const raw = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  try {
    const url = new URL(raw);
    if (url.protocol === "https:" || url.protocol === "http:") {
      return url.origin;
    }
  } catch {
    // Fall through to the development default below.
  }
  return "http://localhost:8000";
}

const WIDGET = "https://*.leadconnectorhq.com";
const GOOGLE = "https://accounts.google.com";

function contentSecurityPolicy(frameAncestors: string): string {
  const api = apiOrigin();
  const directives: Record<string, string[]> = {
    "default-src": ["'self'"],
    "script-src": [
      "'self'",
      "'unsafe-inline'",
      ...(isDev ? ["'unsafe-eval'"] : []),
      WIDGET,
      GOOGLE,
    ],
    "style-src": ["'self'", "'unsafe-inline'", WIDGET, GOOGLE],
    "img-src": ["'self'", "data:", "blob:", api, WIDGET],
    "font-src": ["'self'", "data:", WIDGET],
    "connect-src": [
      "'self'",
      api,
      WIDGET,
      "wss://*.leadconnectorhq.com",
      GOOGLE,
      ...(isDev ? ["ws:"] : []),
    ],
    "frame-src": [WIDGET, GOOGLE],
    "frame-ancestors": [frameAncestors],
    "form-action": [
      "'self'",
      api,
      "https://checkout.stripe.com",
      "https://billing.stripe.com",
    ],
    "base-uri": ["'self'"],
    "object-src": ["'none'"],
  };
  return Object.entries(directives)
    .map(([name, sources]) => `${name} ${sources.join(" ")}`)
    .join("; ");
}

function securityHeaders(frameAncestors: string, denyFraming: boolean) {
  return [
    {
      key: "Content-Security-Policy",
      value: contentSecurityPolicy(frameAncestors),
    },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    {
      // Camera stays available to this origin for the witness photo
      // (inside the embed frame, the host page must still delegate it
      // with `allow="camera"`); microphone and geolocation are off.
      key: "Permissions-Policy",
      value: "camera=(self), microphone=(), geolocation=()",
    },
    ...(denyFraming ? [{ key: "X-Frame-Options", value: "DENY" }] : []),
  ];
}

const nextConfig: NextConfig = {
  async headers() {
    return [
      {
        // Everything except the embed ceremony.
        source: "/((?!embed(?:/|$)).*)",
        headers: securityHeaders("'none'", true),
      },
      {
        // The embed ceremony stays frameable by https parents (http
        // localhost for development). No X-Frame-Options here: it has
        // no allowlist form, so frame-ancestors carries the rule.
        source: "/embed/:path*",
        headers: securityHeaders(
          "https: http://localhost:* http://127.0.0.1:*",
          false
        ),
      },
    ];
  },
};

export default nextConfig;
