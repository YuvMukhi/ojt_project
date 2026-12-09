import type { Metadata } from "next";
import { Bricolage_Grotesque, DM_Mono, Instrument_Sans } from "next/font/google";
import { Toaster } from "sonner";

import "./globals.css";

const body = Instrument_Sans({ subsets: ["latin"], variable: "--font-body" });
const heading = Bricolage_Grotesque({
  subsets: ["latin"],
  axes: ["wdth"],
  variable: "--font-heading",
});
const code = DM_Mono({ subsets: ["latin"], weight: ["400", "500"], variable: "--font-code" });

export const metadata: Metadata = {
  title: "Workspace — Data Analysis & Document Studio",
  description: "Enterprise Data Analysis (Chat with Data) and Office Document Studio (PPTX & DOCX).",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${body.variable} ${heading.variable} ${code.variable}`}>
      <body className="min-h-screen font-sans antialiased selection:bg-gold-200 selection:text-ink">
        {children}
        <Toaster
          position="bottom-right"
          toastOptions={{
            style: {
              borderRadius: "10px",
              fontSize: "13px",
              background: "#ffffff",
              color: "#1e1226",
              border: "1px solid #e3dce8",
            },
          }}
        />
      </body>
    </html>
  );
}
