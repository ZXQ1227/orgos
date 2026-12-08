import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "./workbench-ui.css";
import { AuthTokenBar } from "./auth-token-bar";

export const metadata: Metadata = {
  title: "OrgOS · Company Console",
  description: "An accountable operating system for autonomous AI companies",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <AuthTokenBar />
        <div className="app-viewport">{children}</div>
      </body>
    </html>
  );
}
