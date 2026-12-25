import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  images: {
    unoptimized: true,
  },
  // Pages that needed an account. Old links and bookmarks go to Create.
  async redirects() {
    return ["/signin", "/watchlist", "/billing"].map((source) => ({
      source,
      destination: "/app",
      permanent: false,
    }));
  },
};

export default nextConfig;
