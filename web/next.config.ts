import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  images: {
    unoptimized: true,
  },
  // The site opens straight on Create. Pages that were removed go there too.
  async redirects() {
    return ["/", "/sample", "/signin", "/watchlist", "/billing"].map((source) => ({
      source,
      destination: "/app",
      permanent: false,
    }));
  },
};

export default nextConfig;
