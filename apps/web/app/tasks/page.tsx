"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Act, Loading } from "@/components/bits";
import { useToast } from "@/components/Shell";
import { TaskForm } from "@/components/TaskForm";
import { api, useApi, type TaskBrief } from "@/lib/api";
import { DONE, span, statusWord, when } from "@/lib/words";

const GROUPS: { title: string; of: string[] }[] = [
  { title: "결정이 필요한 일", of: ["WAITING_APPROVAL", "WAITING_USER", "PAUSED_BUDGET", "PAUSED_POLICY"] },
  { title: "하고 있는 일", of: ["PLANNING", "RUNNING", "VERIFYING", "RETRY_WAIT"] },
  { title: "순서를 기다리는 일", of: ["QUEUED"] },
  { title: "끝낸 일", of: ["COMPLETED"] },
  { title: "끝내지 못했거나 중단한 일", of: ["FAILED", "CANCELLED"] },
];

export default function Tasks() {
  const router = useRouter();
  const toast = useToast();
  const { data, error, reload } = useApi<TaskBrief[]>("/api/tasks?limit=200", 3000);
  return (
    <div className="page">
      <h1>맡긴 일</h1>
      <details className="make">
        <summary>일을 직접 적어 맡기기</summary>
        <TaskForm heading="새로 맡길 일" started={(r) => router.push(`/chat/?id=${r.conversation_id}`)} />
      </details>
      {!data && <Loading error={error} retry={reload} />}
      {data?.length === 0 && (
        <p className="empty">
          아직 맡긴 일이 없습니다. <Link href="/">홈</Link>에서 말로 부탁하면 비서가 할 일을 정리해 보여 줍니다.
        </p>
      )}
      {data &&
        GROUPS.map((g) => {
          const rows = data.filter((t) => g.of.includes(t.status));
          return (
            rows.length > 0 && (
              <section key={g.title}>
                <h2>
                  {g.title} <span className="h-count">{rows.length}</span>
                </h2>
                <ul className="rows">
                  {rows.map((t) => (
                    <li key={t.id} className={t.status === "WAITING_APPROVAL" ? "is-ask" : undefined}>
                      <Link href={`/chat/?id=${t.conversation_id}`}>
                        <b>{t.title}</b>
                        <span>
                          {statusWord(t.status)}, {when(t.finished_at ?? t.created_at)}
                          {t.elapsed_ms > 0 && `, ${span(t.elapsed_ms)} 걸림`}
                        </span>
                        {t.status_detail && t.status !== "COMPLETED" && <small>{t.status_detail}</small>}
                      </Link>
                      {!DONE.includes(t.status) && (
                        <Act
                          className="plain is-danger"
                          run={async () => {
                            await api(`/api/tasks/${t.id}/cancel`, "POST");
                            toast("중단했습니다. 이미 한 일은 되돌리지 않습니다.");
                            await reload();
                          }}
                        >
                          중단
                        </Act>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )
          );
        })}
    </div>
  );
}
