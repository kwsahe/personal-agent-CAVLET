"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Composer } from "@/components/Composer";
import { useStatus } from "@/components/Shell";
import { useApi, type Status, type TaskBrief } from "@/lib/api";
import { DONE, hour, statusWord, when } from "@/lib/words";

const TRY = [
  "https://example.com 내용을 확인해 줘",
  "“우유, 달걀, 대파”를 장보기.txt 문서로 저장해 줘",
  "나는 세 줄로 짧게 정리한 답을 좋아해. 기억해 줘",
];

function greeting(s: Status | null, open: TaskBrief[]): [string, string] {
  const h = hour();
  // 상태를 받기 전 화면은 빌드할 때 미리 만들어진다. 시각에 따라 바뀌는 말을 넣으면 여는 때와 어긋난다.
  const hello = !s ? "안녕하세요" : h < 5 ? "늦은 밤이네요" : h < 12 ? "좋은 아침이에요" : h < 18 ? "좋은 오후예요" : "좋은 저녁이에요";
  if (s?.emergency_stop) return ["모두 멈춰 두었어요", "다시 시작하려면 위에서 비상 정지를 해제해 주세요."];
  const ask = open.find((t) => t.status === "WAITING_APPROVAL");
  if (ask) return ["결정해 주실 일이 있어요", `‘${ask.title}’에서 승인을 기다리고 있어요.`];
  const now = open.find((t) => ["PLANNING", "RUNNING", "VERIFYING"].includes(t.status));
  if (now) return [`${hello}. 일하고 있어요`, `지금은 ‘${now.title}’ 차례예요. 다른 일도 맡기시면 줄을 세워 둘게요.`];
  return [hello, "맡길 일이나 궁금한 것을 적어 주세요."];
}

export default function Home() {
  const router = useRouter();
  const { status } = useStatus();
  const [text, setText] = useState("");
  const { data: tasks } = useApi<TaskBrief[]>("/api/tasks?kind=all&limit=60", 4000);
  const { data: talks } = useApi<{ id: string; title: string; updated_at: string }[]>("/api/conversations?limit=8");
  const open = (tasks ?? []).filter((t) => !DONE.includes(t.status));
  const [title, sub] = greeting(status, open);
  const busy = new Set(open.map((t) => t.conversation_id));
  const recent = (talks ?? []).filter((t) => !busy.has(t.id)).slice(0, 6);

  return (
    <div className="home">
      <h1>{title}</h1>
      <p className="lead">{sub}</p>

      <Composer big text={text} setText={setText} sent={(r) => router.push(`/chat/?id=${r.conversation_id}`)} />

      {status?.practice && (
        <p className="note">
          지금은 <b>연습 모드</b>입니다. AI 모델이 연결되지 않아 정해진 규칙으로만 답합니다. 웹 브라우저와 가상 데스크톱은 실제로
          움직입니다. <Link href="/settings/#models">모델 연결하기</Link>
        </p>
      )}
      {status?.notices.map((n) => (
        <p className="note is-alert" key={n.text}>
          {n.text} <Link href={n.kind === "budget" ? "/budget/" : "/settings/#models"}>확인하기</Link>
        </p>
      ))}

      {open.length > 0 && (
        <section>
          <h2>이어서 하기</h2>
          <ul className="rows">
            {open.map((t) => (
              <li key={t.id} className={t.status === "WAITING_APPROVAL" ? "is-ask" : undefined}>
                <Link href={`/chat/?id=${t.conversation_id}`}>
                  <b>{t.title}</b>
                  <span>{statusWord(t.status)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {recent.length > 0 ? (
        <section>
          <h2>최근 대화</h2>
          <ul className="rows">
            {recent.map((t) => (
              <li key={t.id}>
                <Link href={`/chat/?id=${t.id}`}>
                  <b>{t.title}</b>
                  <span>{when(t.updated_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        talks &&
        open.length === 0 && (
          <section>
            <h2>이렇게 말해 보세요</h2>
            <ul className="tries">
              {TRY.map((t) => (
                <li key={t}>
                  <button
                    type="button"
                    onClick={() => {
                      setText(t);
                      document.getElementById("message")?.focus();
                    }}
                  >
                    {t}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )
      )}
    </div>
  );
}
