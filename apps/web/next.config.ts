import type { NextConfig } from "next";

// 화면은 정적 파일로 만들어 파이썬 서버가 한 주소(127.0.0.1:8321)에서 함께 내보낸다.
const config: NextConfig = { output: "export", trailingSlash: true, images: { unoptimized: true } };

export default config;
