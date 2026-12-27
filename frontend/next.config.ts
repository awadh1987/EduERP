import type { NextConfig } from "next";

const internalApiUrl =
  process.env.INTERNAL_API_URL ||
  process.env.INTERNAL_API_BASE_URL ||
  "http://127.0.0.1:8120";

const nextConfig: NextConfig = {
  images: {
    unoptimized: true,
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value:
              "frame-src 'self' https://meet.jit.si https://*.jit.si https://meet.ffmuc.net https://*.youtube.com https://www.youtube-nocookie.com https://player.vimeo.com https:;",
          },
          {
            key: "Permissions-Policy",
            value: "camera=*, microphone=*, display-capture=*, fullscreen=*",
          },
        ],
      },
    ];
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
