import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Saksham — H/West Livelihood Assistant",
  description: "AI-powered livelihood advisory for H/West Ward, Mumbai",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
