/** 화면에 쓰는 말. 상태 이름은 모두 여기서 정한다. */

export const DONE = ["COMPLETED", "FAILED", "CANCELLED"];
export const RUNNING = ["PLANNING", "RUNNING", "VERIFYING"];
export const PAUSED = ["WAITING_USER", "RETRY_WAIT", "PAUSED_BUDGET", "PAUSED_POLICY"];

const STATUS: Record<string, string> = {
  QUEUED: "순서 기다리는 중",
  PLANNING: "요청 분석 중",
  RUNNING: "작업 실행 중",
  VERIFYING: "결과 검증 중",
  WAITING_APPROVAL: "사용자 승인 대기 중",
  WAITING_USER: "멈춤, 답을 기다림",
  RETRY_WAIT: "잠시 뒤 다시 시도",
  COMPLETED: "끝냄",
  FAILED: "끝내지 못함",
  CANCELLED: "중단함",
  PAUSED_BUDGET: "비용 한도로 멈춤",
  PAUSED_POLICY: "멈춤",
};
export const statusWord = (s: string) => STATUS[s] ?? s;

export const MEMORY_TYPE = { preference: "취향", semantic: "사실", episodic: "있었던 일", procedural: "일하는 방법" };

export const ABILITY = { web: "웹 브라우저", gui: "가상 데스크톱" };

/** 이 PC 를 다루는 방식 */
export const INPUT = {
  visible: { label: "마우스를 움직여 누르기", note: "커서가 화면에서 실제로 움직이고, 글은 키보드로 입력합니다." },
  accessibility: {
    label: "마우스를 움직이지 않고 누르기",
    note: "단추와 칸을 Windows 접근성 기능으로 바로 다룹니다. 더 빠르지만 움직임이 보이지 않습니다.",
  },
};

/** 화면을 보는 방식 */
export const WAY = {
  accessibility: {
    label: "글로 보기",
    how: "글로",
    note: "단추와 칸의 이름을 목록으로 읽습니다. 싸고 정확하지만, 그림으로 된 단추는 보지 못합니다.",
  },
  vision: {
    label: "그림으로 보기",
    how: "그림으로",
    note: "화면을 사진처럼 찍어 보고 좌표로 누릅니다. 그림으로 된 화면도 다루지만 비용이 더 듭니다.",
  },
};

export const EFFORT: Record<string, string> = { low: "낮음", medium: "보통", high: "높음" };

export const usd = (micro: number) => {
  return `$${(micro / 1_000_000).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;
};

export const num = (n: number) => n.toLocaleString("ko-KR");

let zone = "Asia/Seoul";
export const setZone = (tz: string) => void (zone = tz);

const day = (d: Date) => d.toLocaleDateString("sv-SE", { timeZone: zone });

export function when(iso: string): string {
  const d = new Date(iso);
  const time = d.toLocaleTimeString("ko-KR", { timeZone: zone, hour: "numeric", minute: "2-digit" });
  const now = new Date();
  if (day(d) === day(now)) return `오늘 ${time}`;
  if (day(d) === day(new Date(now.getTime() - 86_400_000))) return `어제 ${time}`;
  return `${d.toLocaleDateString("ko-KR", { timeZone: zone, month: "long", day: "numeric" })} ${time}`;
}

export const hour = () => Number(new Date().toLocaleTimeString("en-GB", { timeZone: zone, hour: "2-digit" }).slice(0, 2));

export function span(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  return s < 60 ? `${s}초` : `${Math.floor(s / 60)}분 ${s % 60}초`;
}

export const size = (bytes: number) =>
  bytes < 1024
    ? `${bytes}바이트`
    : bytes < 1024 * 1024
      ? `${Math.round(bytes / 1024)}KB`
      : `${(bytes / 1024 / 1024).toFixed(1)}MB`;

/** 받침에 따라 조사를 고른다. 예: josa("모리", "이", "가") → "모리가" */
export function josa(word: string, withFinal: string, without: string): string {
  const c = word.charCodeAt(word.length - 1);
  const final = c >= 0xac00 && c <= 0xd7a3 ? (c - 0xac00) % 28 > 0 : /[bcdfgklmnpqrtlmnr013678]$/i.test(word);
  return word + (final ? withFinal : without);
}
