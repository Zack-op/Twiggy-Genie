import type { Metadata } from "next";
import { GenieProvider } from "@/components/genie-provider";
import { SiteHeader } from "@/components/site-header";
import "./globals.css";

export const metadata: Metadata = {
  title: "Twiggy Genie — thoughtful food ordering",
  description: "Tell Genie what you’re in the mood for. Twiggy checks the details and helps you order.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body><GenieProvider><SiteHeader />{children}</GenieProvider></body></html>;
}
