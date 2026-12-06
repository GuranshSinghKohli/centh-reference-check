import type { NextConfig } from "next";

// Every page polls the FastAPI backend from the browser, so there is nothing to prerender or cache.
const nextConfig: NextConfig = {
  // Next allows one dev server per build folder; e2e uses its own so it can run beside `npm run dev`.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  devIndicators: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
