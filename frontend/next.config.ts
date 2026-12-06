import type { NextConfig } from "next";

// Every page polls the FastAPI backend from the browser, so there is nothing to prerender or cache.
const nextConfig: NextConfig = {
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
