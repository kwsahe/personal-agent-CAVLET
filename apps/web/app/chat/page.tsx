"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Loading, Prose } from "@/components/bits";
import { Composer } from "@/components/Composer";
import { Panel } from "@/components/Panel";
import { useStatus } from "@/components/Shell";
import { ChatProgress, TaskCard } from "@/components/TaskCard";
import { TaskForm } from "@/components/TaskForm";
import { useApi, type ChatMessage, type Conversation } from "@/lib/api";
import { DONE, when } from "@/lib/words";

// 브라우저는 한 주소에 연결을 6개까지만 연다. 실시간 연결은 최근 작업 3개까지만 쓴다.
const LIVE = 3;

function Recalled({ message }: { message: ChatMessage }) {
  if (!message.memories.length) return null;
  return (
    <details className="recalled">
      <summary>
        <mark>기억 {message.memories.length}개를 참고했어요</mark>
      </summary>
      <ul>
        {message.memories.map((m) => (
          <li key={m.id}>{m.content ?? "지금은 지운 기억"}</li>
        ))}
      </ul>
      <Link href="/memory/">기억 고치기</Link>
    </details>
  );
}

function Chat() {
  const id = useSearchParams().get("id");
  const router = useRouter();
  const { status, refresh } = useStatus();
  const { data, error, reload } = useApi<Conversation>(id ? `/api/conversations/${id}` : null);
  const [text, setText] = useState("");
  const [panel, setPanel] = useState<string | null>(null);
  const [hidden, setHidden] = useState<string[]>([]);
  const end = useRef<HTMLDivElement>(null);

  const changed = useCallback(() => {
    void reload();
    void refresh();
  }, [reload, refresh]);

  const count = data?.messages.length ?? 0;
  useEffect(() => {
    if (count) end.current?.scrollIntoView({ block: "end" });
  }, [count]);

  if (!id) {
    return (
      <div className="home">
        <h1>새 대화</h1>
        <Composer big text={text} setText={setText} sent={(r) => router.push(`/chat/?id=${r.conversation_id}`)} />
      </div>
    );
  }
  if (!data) return <Loading error={error} retry={reload} />;

  const tasks = new Map(data.tasks.map((t) => [t.id, t]));
  const open = data.tasks.filter((t) => !DONE.includes(t.status));
  const live = new Set(open.slice(-LIVE).map((t) => t.id));
  const shown = panel ? tasks.get(panel) : undefined;

  return (
    <div className={`talk${shown ? " has-panel" : ""}`}>
      <div className="talk-main">
        <header className="talk-head">
          <h1>{data.title}</h1>
          <Link href="/">새로 말하기</Link>
        </header>
        <ol className="messages">
          {data.messages.map((m) => {
            const t = m.meta.task_id ? tasks.get(m.meta.task_id) : undefined;
            if (m.role === "note") {
              return (
                t && (
                  <li key={m.id}>
                    <TaskCard
                      brief={t}
                      live={live.has(t.id)}
                      panelOpen={panel === t.id}
                      openPanel={() => setPanel(panel === t.id ? null : t.id)}
                      changed={changed}
                    />
                  </li>
                )
              );
            }
            if (m.role === "user") {
              return (
                <li key={m.id} className="mine">
                  <p>{m.content}</p>
                  {t && !DONE.includes(t.status) && <ChatProgress brief={t} changed={changed} />}
                </li>
              );
            }
            return (
              <li key={m.id} className={m.meta.failed ? "theirs is-failed" : "theirs"}>
                <Prose text={m.content} />
                <Recalled message={m} />
                <p className="meta">
                  {when(m.created_at)}
                  {t?.model && `, ${t.model}`}
                </p>
                {m.meta.proposal && !hidden.includes(m.id) && (
                  <TaskForm
                    heading="이 일을 시작할까요?"
                    initial={m.meta.proposal}
                    conversation={data.id}
                    started={() => {
                      setHidden([...hidden, m.id]);
                      changed();
                    }}
                  />
                )}
              </li>
            );
          })}
        </ol>
        <div ref={end} />
        <div className="talk-foot">
          <Composer conversation={data.id} text={text} setText={setText} sent={changed} />
          {status?.practice && <p className="hint">연습 모드: 정해진 규칙으로만 답합니다.</p>}
        </div>
      </div>
      {shown && <Panel key={shown.id} brief={shown} close={() => setPanel(null)} />}
    </div>
  );
}

export default function Page() {
  return (
    <Suspense>
      <Chat />
    </Suspense>
  );
}
