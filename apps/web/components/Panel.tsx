"use client";

import { useEffect, useRef, useState, type MouseEvent } from "react";
import { messageOf, type TaskBrief } from "@/lib/api";
import { nowWord, sentence, useTask } from "@/lib/task";
import { EFFORT, INPUT, span, usd, WAY, when } from "@/lib/words";
import { costWord, Elapsed } from "./TaskCard";

const KEYS = [
  ["Return", "Enter"],
  ["BackSpace", "지우기"],
  ["Tab", "Tab"],
  ["Escape", "Esc"],
  ["ctrl+s", "저장"],
] as const;

/** 일하는 화면과 기록. 격리된 화면을 보여 주고, 이 PC 에서는 사용자가 허락했을 때만 비서가 연 창의 그림을 보여 준다. */
export function Panel({ brief, close }: { brief: TaskBrief; close: () => void }) {
  const { task, events, error } = useTask(brief.id, true);
  const [mine, setMine] = useState<{ src: string } | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const img = useRef<HTMLImageElement>(null);
  const root = useRef<HTMLElement>(null);
  useEffect(() => root.current?.focus({ preventScroll: true }), []);

  async function act(action: string, args: object = {}) {
    setBusy(true);
    setProblem("");
    try {
      const r = await fetch(`/api/tasks/${brief.id}/desktop`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ action, args }),
      });
      if (!r.ok) throw new Error((await r.json()).error.message);
      const src = URL.createObjectURL(await r.blob());
      if (mine) URL.revokeObjectURL(mine.src);
      setMine({ src });
    } catch (e) {
      setProblem(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  function click(e: MouseEvent, action: string) {
    const box = img.current?.getBoundingClientRect();
    if (!box || !task?.screen || busy) return;
    const [w, h] = task.screen.size;
    const x = Math.round(((e.clientX - box.left) / box.width) * w);
    const y = Math.round(((e.clientY - box.top) / box.height) * h);
    void act(action, { coordinate: [Math.min(w - 1, Math.max(0, x)), Math.min(h - 1, Math.max(0, y))] });
  }

  const control = !!mine && !!task?.can_control;
  const here = task?.environment === "windows";
  const log = events.map((e) => ({ ...e, text: sentence(e) })).filter((e) => e.text);
  return (
    <aside
      ref={root}
      className="panel"
      aria-label="작업 자세히 보기"
      tabIndex={-1}
      onKeyDown={(e) => e.key === "Escape" && close()}
    >
      <header>
        <h2>{brief.title}</h2>
        <button type="button" className="plain" onClick={close}>
          닫기
        </button>
      </header>
      {!task ? (
        <p className="empty">{error ?? "읽어 오는 중"}</p>
      ) : (
        <>
          {task.screen ? (
            <figure>
              {control ? (
                <img
                  ref={img}
                  className="is-mine"
                  src={mine.src}
                  alt="가상 데스크톱 화면. 누르면 그 자리를 클릭합니다."
                  onClick={(e) => click(e, "left_click")}
                  onDoubleClick={(e) => click(e, "double_click")}
                  data-busy={busy ? "" : undefined}
                />
              ) : (
                <img
                  src={`/api/artifacts/${task.screen.id}`}
                  width={task.screen.size[0]}
                  height={task.screen.size[1]}
                  alt="비서가 마지막으로 본 화면"
                />
              )}
              <figcaption>
                {control
                  ? "직접 조작하는 중입니다. 화면을 눌러 보세요."
                  : `${here ? "비서가 연 창" : "비서가 쓰는 격리된 화면"}, ${when(task.screen.at)}`}
              </figcaption>
            </figure>
          ) : (
            <p className="empty">
              {here
                ? "이 PC의 창은 그림으로 남기지 않습니다. 설정에서 켜면 비서가 연 창만 보여 줍니다."
                : "아직 연 화면이 없습니다."}
            </p>
          )}

          {task.can_control && !control && (
            <button type="button" onClick={() => void act("screenshot")} disabled={busy}>
              화면을 직접 조작하기
            </button>
          )}
          {control && (
            <div className="control">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (text) void act("type", { text }).then(() => setText(""));
                }}
              >
                <label htmlFor="typing">입력할 글</label>
                <div className="row">
                  <input id="typing" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" />
                  <button type="submit" disabled={busy || !text}>
                    입력
                  </button>
                </div>
              </form>
              <div className="row">
                {KEYS.map(([k, label]) => (
                  <button key={k} type="button" disabled={busy} onClick={() => void act("key", { text: k })}>
                    {label}
                  </button>
                ))}
              </div>
              <p className="hint">마친 뒤 왼쪽 카드의 ‘이어서 하기’를 누르면 비서가 바뀐 화면부터 확인합니다.</p>
            </div>
          )}
          {problem && (
            <p className="field-error" role="alert">
              {problem}
            </p>
          )}

          <dl className="facts">
            <div>
              <dt>상태</dt>
              <dd>{nowWord(task, events)}</dd>
            </div>
            <div>
              <dt>일하는 곳</dt>
              <dd>{here ? `이 PC, ${INPUT[task.input_mode].label}` : "격리된 화면"}</dd>
            </div>
            {here && (
              <div>
                <dt>다루는 프로그램</dt>
                <dd>{task.progress.program ?? "아직 없음"}</dd>
              </div>
            )}
            {task.calls.length > 0 && (
              <div>
                <dt>모델</dt>
                <dd>
                  {task.calls.at(-1)!.model}
                  {task.effort && `, 사고 수준 ${EFFORT[task.effort]}`}
                </dd>
              </div>
            )}
            {task.capabilities.includes("gui") && task.screen_mode && (
              <div>
                <dt>화면을 보는 방식</dt>
                <dd>{WAY[task.screen_mode].label}</dd>
              </div>
            )}
            <div>
              <dt>걸린 시간</dt>
              <dd>
                <Elapsed task={task} />
              </dd>
            </div>
            <div>
              <dt>행동</dt>
              <dd>
                {task.progress.actions}번 (많아야 {task.progress.action_limit}번)
              </dd>
            </div>
            <div>
              <dt>모델에게 물음</dt>
              <dd>
                {task.progress.model_calls}번 (많아야 {task.progress.model_limit}번)
              </dd>
            </div>
            <div>
              <dt>비용</dt>
              <dd>
                {costWord(task)}
                <small>
                  한도 {usd(task.cost.limit_micro)}, 더 쓸 수 있는 돈{" "}
                  {usd(Math.max(0, task.cost.limit_micro - task.cost.settled_micro - task.cost.held_micro))}
                </small>
              </dd>
            </div>
          </dl>

          <h3>목표</h3>
          <p className="goal">{task.goal}</p>

          <h3>한 일</h3>
          <ol className="log">
            {log.map((e) => (
              <li key={e.seq}>
                <time dateTime={e.at}>{when(e.at).replace("오늘 ", "")}</time>
                {e.text}
              </li>
            ))}
          </ol>

          {task.calls.length > 0 && (
            <details>
              <summary>모델을 고른 이유</summary>
              <ul className="calls">
                {task.calls.map((c, i) => (
                  <li key={i}>
                    <b>{c.model}</b> {c.reason}
                    <small>
                      {c.latency_ms !== null && `${span(c.latency_ms)} 걸림. `}
                      {c.status === "FAILED" && "응답을 받지 못함. "}
                      {c.masked &&
                        `보내기 전에 가린 정보: ${Object.entries(c.masked)
                          .map(([k, n]) => `${k} ${n}개`)
                          .join(", ")}`}
                    </small>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </aside>
  );
}
