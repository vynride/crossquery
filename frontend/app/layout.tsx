import type { Metadata } from "next";
import { Fraunces, Inter, JetBrains_Mono } from "next/font/google";

import { LogoMark } from "@/components/logo";
import { Nav } from "@/components/nav";

import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });
const fraunces = Fraunces({ subsets: ["latin"], variable: "--font-fraunces" });
const jetbrains = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-jetbrains",
});

export const metadata: Metadata = {
  title: "CrossQuery",
  description:
    "Natural-language querying across heterogeneous stores. Ask once; the engine plans, validates and executes across PostgreSQL and MongoDB.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html
      lang="en"
      className={`${inter.variable} ${fraunces.variable} ${jetbrains.variable}`}
    >
      <body className="flex min-h-screen flex-col bg-canvas text-ink antialiased">
        <Nav />
        <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8">
          {children}
        </main>
        <footer className="mt-12">
          <div className="sunset-stripe h-1 w-full" />
          <div className="bg-cream">
            <div className="mx-auto flex max-w-6xl flex-col gap-1 px-6 py-8 text-sm text-steel sm:flex-row sm:items-center sm:justify-between">
              <span className="flex items-center gap-2">
                <LogoMark className="h-5 w-5" />
                <span className="font-display text-lg text-ink">
                  CrossQuery
                </span>
              </span>
              <span>
                Read-only federation across PostgreSQL and MongoDB. Plans are
                validated before execution.
              </span>
            </div>
          </div>
        </footer>
      </body>
    </html>
  );
}
