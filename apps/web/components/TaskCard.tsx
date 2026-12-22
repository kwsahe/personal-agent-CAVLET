"use client";

import { useEffect, useRef, useState } from "react";
import { api, useApi, type Models, type Task, type TaskBrief } from "@/lib/api";
import { nowWord, sentence, useTask } from "@/lib/task";
import { DONE, INPUT, PAUSED, RUNNING, size, span, statusWord, usd, when } from "@/lib/words";
import { Approval } from "./Approval";
import { Act } from "./bits";
import { whyNot } from "./ModelPicker";

/** 실행 중이면 화면이 멈춰 보이지 않게 경과 시간을 이어서 센다. */
export function Elapsed({ task }: { task: Task }) {
  const [at, setAt] = useState(Date.now());
  const base = useRef({ ms: task.elapsed_ms, at: Date.now() });
  if (base.current.ms !== task.elapsed_ms) base.current = { ms: task.elapsed_ms, at: Date.now() };
  const on = RUNNING.includes(task.status);
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setAt(Date.now()), 1000);
    return () => clearInterval(t);
  }, [on]);
  return <>{span(task.elapsed_ms + (on ? Math.max(0, at - base.current.at) : 0))}</>;
}

export function costWord(task: Task): string {
  const { settled_micro: paid, held_micro: held } = task.cost;
  if (!paid && !held) return "비용 없음";
  return `${usd(paid)}${held ? ` + 확인 중 최대 ${usd(held)}` : ""}`;
}

/** 멈춘 작업에 답하거나 그대로 이어 가게 한다. */
export function Resume({ task, done }: { task: Task; done: () => void }) {
  const [text, setText] = useState("");
  const [model, setModel] = useState("");
  const { data: models } = useApi<Models>("/api/models");
  const screen = task.capabilities.includes("gui");
  const others = (models?.models ?? []).filter(
    (m) =>
      !m.legacy &&
      m.provider !== "fake" &&
      m.id !== task.model_choice &&
      !whyNot(m, screen, task.environment === "windows", task.screen_mode),
  );
  const asks = task.error_code === "QUESTION";
  const go = (body: object) => async () => {
    await api(`/api/tasks/${task.id}/resume`, "POST", body);
    setText("");
    done();
  };
  return (
    <div className="resume">
      <label htmlFor={`r${task.id}`}>{asks ? "답하기" : "덧붙일 말 (없으면 비워 두세요)"}</label>
      <textarea id={`r${task.id}`} rows={2} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="row">
        <Act className="primary" disabled={asks && !text.trim()} run={go({ message: text, model: model || undefined })}>
          {asks ? "답 보내기" : "이어서 하기"}
        </Act>
        {!asks && others.length > 0 && (
          <label>
            <span className="hidden">이어서 할 모델</span>
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              <option value="">모델 그대로</option>
              {others.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label} ({m.paid ? "유료" : "무료"})
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
    </div>
  );
}

/** 대화 안에 놓이는 작업 카드. 관찰한 사실만 보여 주고 진행률은 꾸미지 않는다. */
export function TaskCard({
  brief,
  live,
  openPanel,
  panelOpen,
  changed,
}: {
  brief: TaskBrief;
  live: boolean;
  openPanel: () => void;
  panelOpen: boolean;
  changed: () => void;
}) {
  const { task, events, error, reload } = useTask(brief.id, live);
  const status = task?.status;
  const before = useRef(brief.status);
  useEffect(() => {
    if (status && status !== before.current) {
      before.current = status;
      changed();
    }
  }, [status, changed]);

  if (!task) return <div className="card">{error ?? brief.title}</div>;
  const done = DONE.includes(task.status);
  const last = events.map(sentence).filter(Boolean).at(-1);
  const bad = task.result?.checks?.filter((c) => !c.ok) ?? [];
  return (
    <article className={`card is-${task.status.toLowerCase()}`}>
      <header>
        <h3>{task.title}</h3>
        <span className="card-state">{nowWord(task, events)}</span>
      </header>
      {task.environment === "windows" && (
        <p className="hint">
          이 PC에서, {INPUT[task.input_mode].label}
          {task.progress.program && `, ${task.progress.program}`}
        </p>
      )}
      {task.status_detail && !task.approval && task.status !== "COMPLETED" && <p className="card-detail">{task.status_detail}</p>}
      {!done && !task.approval && last && last !== task.status_detail && (
        <p className="card-last" aria-live="polite">
          {last}
        </p>
      )}
      {task.approval && <Approval key={task.approval.id} info={task.approval} done={reload} />}
      {PAUSED.includes(task.status) && task.status !== "RETRY_WAIT" && <Resume task={task} done={reload} />}

      {task.files.length > 0 && (
        <ul className="files" aria-label="만든 파일">
          {task.files.map((f) => (
            <li key={f.id}>
              <a href={`/api/artifacts/${f.id}`} download>
                {f.name}
              </a>
              <span>{size(f.size)}</span>
            </li>
          ))}
        </ul>
      )}
      {!!task.result?.pages?.length && (
        <details>
          <summary>직접 열어 본 페이지 {task.result.pages.length}곳</summary>
          <ul className="sources">
            {task.result.pages.map((p) => (
              <li key={p.url}>
                <a href={p.url} target="_blank" rel="noreferrer noopener">
                  {p.title || p.url}
                </a>
                <span>{when(p.accessed_at)}에 확인</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {!!task.result?.checks?.length && (
        <details open={bad.length > 0}>
          <summary>{bad.length ? `점검에서 부족한 점 ${bad.length}개` : "결과 점검 통과"}</summary>
          <ul className="checks">
            {task.result.checks.map((c) => (
              <li key={c.name}>
                <b>{c.ok ? "통과" : "부족"}</b> {c.name}: {c.detail}
              </li>
            ))}
          </ul>
        </details>
      )}

      <footer>
        <span>
          <Elapsed task={task} />, 행동 {task.progress.actions}번, 모델 호출 {task.progress.model_calls}번
          {task.progress.refused > 0 && ` (붐벼서 거절 ${task.progress.refused}번)`}, {costWord(task)}
        </span>
        <span className="row">
          {RUNNING.includes(task.status) && (
            <Act
              className="plain"
              busy="멈추는 중"
              run={async () => {
                await api(`/api/tasks/${task.id}/pause`, "POST");
              }}
            >
              일시정지
            </Act>
          )}
          {!done && (
            <Act
              className="plain is-danger"
              busy="중단하는 중"
              run={async () => {
                await api(`/api/tasks/${task.id}/cancel`, "POST");
                await reload();
              }}
            >
              중단
            </Act>
          )}
          <button type="button" className="plain" aria-expanded={panelOpen} onClick={openPanel}>
            {panelOpen ? "자세히 닫기" : "자세히 보기"}
          </button>
        </span>
      </footer>
    </article>
  );
}

/** 답을 기다리는 동안의 채팅. 작업 카드보다 가볍게 한 줄로 보여 준다. */
export function ChatProgress({ brief, changed }: { brief: TaskBrief; changed: () => void }) {
  const { task, events, reload } = useTask(brief.id, true);
  const status = task?.status ?? brief.status;
  const before = useRef(brief.status);
  useEffect(() => {
    if (status !== before.current) {
      before.current = status;
      changed();
    }
  }, [status, changed]);
  const last = events.map(sentence).filter(Boolean).at(-1);
  return (
    <div className="thinking">
      {task?.approval ? (
        <Approval key={task.approval.id} info={task.approval} done={reload} />
      ) : (
        <p aria-live="polite">{task?.status_detail || last || statusWord(status)}</p>
      )}
      {task && PAUSED.includes(status) && status !== "RETRY_WAIT" && <Resume task={task} done={reload} />}
    </div>
  );
}
