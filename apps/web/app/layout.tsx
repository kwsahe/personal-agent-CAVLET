import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@fontsource/gowun-dodum/400.css";
import "@fontsource/ibm-plex-sans-kr/400.css";
import "@fontsource/ibm-plex-sans-kr/600.css";
import "./globals.css";
import { Shell } from "@/components/Shell";

export const metadata: Metadata = { title: "Personal Agent", description: "이 PC에서 일하는 개인 비서" };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
