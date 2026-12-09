import type { Metadata } from "next";
import "./globals.css";

import { SessionProvider } from "@/components/session/SessionProvider";

export const metadata: Metadata = {
  title: "Nitya Policy Docs",
  description: "Ask your documents a question and get cited answers.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col bg-zinc-50 font-sans text-zinc-900">
        <SessionProvider>{children}</SessionProvider>
      </body>
    </html>
  );
}
