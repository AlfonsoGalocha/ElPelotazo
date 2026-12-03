import type {MetadataRoute} from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "ElPelotazo",
    short_name: "ElPelotazo",
    description: "Inteligencia futbolística y análisis estadístico",
    lang: "es",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#080d19",
    theme_color: "#080d19",
    icons: [
      {src: "/icons/elpelotazo-192.png", sizes: "192x192", type: "image/png", purpose: "any"},
      {src: "/icons/elpelotazo-512.png", sizes: "512x512", type: "image/png", purpose: "any"},
      {src: "/icons/elpelotazo-maskable.png", sizes: "512x512", type: "image/png", purpose: "maskable"},
    ],
  };
}
