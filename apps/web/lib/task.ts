"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, messageOf, type Task, type TaskEvent } from "./api";
import { statusWord } from "./words";

/** 작업 하나를 지켜본다. 서버가 보낸 이벤트가 있을 때만 다시 읽는다. */
export function useTask(id: string, live: boolean) {
  const [task, setTask] = useState<Task | null>(null);
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const reload = useCallback(async () => {
    try {
      setTask(await api<Task>(`/api/tasks/${id}`));
      setError(null);
    } catch (e) {
      setError(messageOf(e));
    }
  }, [id]);

  useEffect(() => {
    setEvents([]);
    void reload();
    if (!live) return;
    const es = new EventSource(`/api/tasks/${id}/events`);
    es.onmessage = (m) => {
      const e = JSON.parse(m.data) as TaskEvent;
      setEvents((old) => (old.some((x) => x.seq === e.seq) ? old : [...old, e]));
      clearTimeout(timer.current);
      timer.current = setTimeout(() => void reload(), 120);
    };
    es.addEventListener("end", () => {
      es.close();
      void reload();
    });
    return () => {
      es.close();
      clearTimeout(timer.current);
    };
  }, [id, live, reload]);

  return { task, events, error, reload };
}

const LOOKING = /state|read|find|list|get_|screenshot|scroll/;

/** 지금 무엇을 하는 중인지. 마지막 기록만 보고 정하고, 얼마나 남았는지는 알 수 없으므로 꾸미지 않는다. */
export function nowWord(task: Task, events: TaskEvent[]): string {
  if (task.status === "PLANNING" || task.status === "RUNNING") {
    const last = events.findLast((e) => ["model_call", "action", "action_failed"].includes(e.type));
    if (last?.type === "model_call") return last.payload.call === 1 ? "요청 분석 중" : "서버 응답 대기 중";
    if (last?.type === "action" && LOOKING.test(String(last.payload.tool))) return "화면 확인 중";
  }
  return statusWord(task.status);
}

/** 사용자에게 보여 줄 만한 기록만 문장으로 바꾼다. */
export function sentence(e: TaskEvent): string | null {
  const p = e.payload as Record<string, string | number | boolean | undefined>;
  switch (e.type) {
    case "action":
    case "user_control":
    case "model_switched":
      return String(p.text ?? "");
    case "action_failed":
      return `되지 않음: ${p.text ?? p.code}`;
    case "blocked":
      return `막음: ${p.reason}`;
    case "model_call":
      return `${p.model}에게 다음 할 일을 물음`;
    case "approval_requested":
      return "승인을 요청함";
    case "approval_decided":
      return p.approved ? "승인받음" : "거절됨";
    case "artifact":
      return `파일 저장: ${p.name}`;
    case "memory_used":
      return "기억을 참고함";
    case "verified":
      return p.ok ? "결과 점검을 통과함" : "결과 점검에서 부족한 점을 찾음";
    case "user_message":
      return `내 답: ${p.text}`;
    case "status":
      return p.detail && p.status !== "WAITING_APPROVAL" ? String(p.detail) : null;
    default:
      return null;
  }
}
