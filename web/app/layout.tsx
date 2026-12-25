import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";
import "@fontsource/ibm-plex-sans-arabic/400.css";
import "@fontsource/ibm-plex-sans-arabic/500.css";
import "@fontsource/ibm-plex-sans-arabic/600.css";
import "./globals.css";
import { LanguageProvider } from "@/lib/i18n";

export const metadata: Metadata = { title: "Facility monitor", description: "Devices, alarms and work orders for your sites", appleWebApp: { capable: true, title: "Facility" }, icons: { icon: "/icon-192.png", apple: "/apple-icon.png" } };
export const viewport: Viewport = { themeColor: "#0a5c68" };

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const lang = (await cookies()).get("lang")?.value === "ar" ? "ar" : "en";
  return (
    <html lang={lang} dir={lang === "ar" ? "rtl" : "ltr"}>
      <body>
        <LanguageProvider lang={lang}>{children}</LanguageProvider>
      </body>
    </html>
  );
}
