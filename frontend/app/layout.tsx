import type { Metadata } from "next";
import { Bricolage_Grotesque, Inter, Noto_Sans_Devanagari } from "next/font/google";
import "./globals.css";

const display = Bricolage_Grotesque({ subsets: ["latin"], variable: "--font-display", weight: ["500", "600", "700"] });
const sans = Inter({ subsets: ["latin"], variable: "--font-sans" });
const deva = Noto_Sans_Devanagari({ subsets: ["devanagari"], variable: "--font-deva", weight: ["400", "500", "600"] });

export const metadata: Metadata = {
  title: "Cadence: AI voice interviews you can audit",
  description: "First-round voice interviews run by an AI interviewer, with every score backed by the candidate's own words.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${display.variable} ${sans.variable} ${deva.variable}`}>
      <body>{children}</body>
    </html>
  );
}
