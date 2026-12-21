"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, messageOf, useApi, type Status } from "@/lib/api";
import { josa, setZone } from "@/lib/words";

const StatusContext = createContext<{ status: Status | null; refresh: () => Promise<void> }>({
  status: null,
  refresh: async () => {},
});
export const useStatus = () => useContext(StatusContext);

const ToastContext = createContext<(text: string) => void>(() => {});
export const useToast = () => useContext(ToastContext);

const NAV = [
  { href: "/", label: "홈" },
  { href: "/tasks/", label: "맡긴 일" },
  { href: "/memory/", label: "기억" },
  { href: "/budget/", label: "비용" },
  { href: "/settings/", label: "설정" },
];

export function stateSentence(s: Status): string {
  if (s.emergency_stop) return "비상 정지 중이에요";
  return { idle: "기다리고 있어요", working: "일하고 있어요", approval: "승인이 필요해요", done: "방금 일을 끝냈어요" }[s.state];
}

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { data, error, reload, setData } = useApi<Status>("/api/system/status", 2500);
  const last = useRef<Status | null>(null);
  if (data) {
    last.current = data;
    setZone(data.timezone);
  }
  const status = data ?? last.current;

  const [toast, setToast] = useState("");
  const show = useCallback((text: string) => setToast(text), []);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 5000);
    return () => clearTimeout(t);
  }, [toast]);

  async function stop(active: boolean) {
    try {
      setData(await api<Status>("/api/system/emergency-stop", "POST", { active }));
      show(active ? "모두 멈췄습니다." : "비상 정지를 해제했습니다. 멈춘 일은 ‘이어서 하기’를 눌러야 계속됩니다.");
    } catch (e) {
      show(messageOf(e));
    }
  }

  async function leavePc() {
    try {
      await api("/api/settings", "PATCH", { windows_control: false });
      await reload();
      show("이 PC 다루기를 껐습니다. 하던 일은 멈춥니다.");
    } catch (e) {
      show(messageOf(e));
    }
  }

  const name = status?.assistant_name ?? "Personal Agent";
  useEffect(() => {
    document.title = status?.state === "approval" ? `승인 필요 - ${name}` : name;
  }, [name, status?.state]);

  return (
    <StatusContext value={{ status, refresh: reload }}>
      <ToastContext value={show}>
        <a className="skip" href="#main">
          본문으로 건너뛰기
        </a>
        <div className="shell">
          <header className="side">
            <Link href="/" className="who">
              <span className="who-name">{name}</span>
              <span className={`who-state is-${status?.emergency_stop ? "approval" : (status?.state ?? "idle")}`}>
                {status ? stateSentence(status) : "연결하는 중"}
              </span>
            </Link>
            <nav aria-label="주 메뉴">
              {NAV.map((n) => {
                const here = n.href === "/" ? path === "/" || path.startsWith("/chat") : path.startsWith(n.href.slice(0, -1));
                return (
                  <Link key={n.href} href={n.href} aria-current={here ? "page" : undefined}>
                    {n.label}
                    {n.href === "/tasks/" && !!status?.waiting_approval && (
                      <span className="count">승인 {status.waiting_approval}</span>
                    )}
                    {n.href === "/memory/" && !!status?.memory_candidates && (
                      <span className="count is-quiet">확인 {status.memory_candidates}</span>
                    )}
                  </Link>
                );
              })}
            </nav>
            {status?.windows_control && !status.emergency_stop && (
              <p className="side-pc" role="status">
                <b>이 PC 다루기가 켜져 있습니다.</b> Ctrl+Alt+F10을 누르면 어디서든 멈춥니다.{" "}
                <button type="button" className="plain" onClick={leavePc}>
                  이 PC 다루기 끄기
                </button>
              </p>
            )}
            {status && !status.emergency_stop && (
              <button type="button" className="stop" onClick={() => stop(true)}>
                비상 정지
              </button>
            )}
          </header>
          <div className="stage">
            {error && (
              <p className="band is-alert" role="alert">
                {error}
              </p>
            )}
            {!error && status && !status.worker_alive && (
              <p className="band" role="status">
                {josa(name, "이", "가")} 일할 준비를 하고 있습니다. 맡긴 일은 준비가 끝나면 시작합니다.
              </p>
            )}
            {status?.emergency_stop && (
              <div className="band is-alert" role="alert">
                <span>비상 정지 중입니다. 새 일, 도구, 모델 호출이 모두 멈춰 있습니다.</span>
                <button type="button" className="plain" onClick={() => stop(false)}>
                  해제하기
                </button>
              </div>
            )}
            <main id="main" tabIndex={-1}>
              {children}
            </main>
          </div>
        </div>
        <p className="toast" role="status" aria-live="polite" data-on={toast ? "" : undefined}>
          {toast}
        </p>
      </ToastContext>
    </StatusContext>
  );
}
