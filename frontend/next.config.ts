import type { NextConfig } from "next";

const internalApiUrl = process.env.INTERNAL_API_URL || "http://api:8000";

const nextConfig: NextConfig = {
  images: {
    unoptimized: true,
  },
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${internalApiUrl}/api/v1/:path*`,
      },
      {
        source: "/media/:path*",
        destination: `${internalApiUrl}/media/:path*`,
      },
    ];
  },
};

export default nextConfig;
