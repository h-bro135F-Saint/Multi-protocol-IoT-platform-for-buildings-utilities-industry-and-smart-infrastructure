import type { MetadataRoute } from "next";

/** Lets a phone keep the site as an app. It opens at the technician's jobs, the one page that works without signal. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Facility monitor", short_name: "Facility", id: "/", start_url: "/jobs", scope: "/", display: "standalone",
    background_color: "#eef3f2", theme_color: "#0a5c68",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-maskable.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
