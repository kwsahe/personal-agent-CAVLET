"use client";

import Link from "next/link";
import { useId, useRef, useState } from "react";
import { api, messageOf, useApi, type Models, type Proposal, type Settings } from "@/lib/api";
import { ABILITY, INPUT } from "@/lib/words";
import { DEFAULT, ModelPicker, type Pick } from "./ModelPicker";

/** 일을 시작하기 전에 내용을 확인하고 고치는 카드. 비서의 제안과 직접 맡기기가 함께 쓴다. */
export function TaskForm({
  initial,
  conversation,
  heading,
  started,
}: {
  initial?: Proposal;
  conversation?: string;
  heading: string;
  started: (r: { conversation_id: string; task_id: string }) => void;
}) {
  const id = useId();
  const [goal, setGoal] = useState(initial?.goal ?? "");
  const [caps, setCaps] = useState<("web" | "gui")[]>(initial?.capabilities ?? ["web"]);
  const [sites, setSites] = useState((initial?.domains ?? []).join(", "));
  const { data: settings } = useApi<Settings>("/api/settings");
  const { data: models } = useApi<Models>("/api/models");
  const pc = settings?.windows;
  const [chosen, setChosen] = useState(false);
  const [input, setInput] = useState<keyof typeof INPUT>("visible");
  const here = chosen && !!pc?.on; // 이 PC 에서 하기
  const screen = here || caps.includes("gui");
  const [pick, setPick] = useState<Pick | null>(null);
  // 평소 모델로 골라 둔 것에서 시작하되, 이 PC 는 늘 무료 모델에서 시작한다
  const now = pick ?? { ...DEFAULT, model: here ? "auto" : (models?.choice ?? "auto") };
  const model = models?.models.find((m) => m.id === now.model);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = useRef("");

  async function start() {
    setBusy(true);
    setError("");
    key.current ||= crypto.randomUUID();
    try {
      const body = {
        goal,
        title: goal === initial?.goal ? initial.title : "",
        capabilities: here ? ["gui"] : caps,
        domains: !here && caps.includes("web") ? sites.split(/[\s,]+/).filter(Boolean) : [],
        environment: here ? "windows" : "docker",
        input_mode: input,
        model: now.model,
        screen_mode: screen ? now.way : "",
        effort: now.effort,
        conversation_id: conversation,
      };
      started(await api("/api/tasks", "POST", body, key.current));
      key.current = "";
    } catch (e) {
      key.current = "";
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="slip"
      onSubmit={(e) => {
        e.preventDefault();
        void start();
      }}
    >
      <h3>{heading}</h3>
      <label htmlFor={`${id}g`}>할 일</label>
      <textarea
        id={`${id}g`}
        required
        maxLength={4000}
        rows={Math.min(8, Math.max(3, goal.split("\n").length + 1))}
        value={goal}
        onChange={(e) => setGoal(e.target.value)}
      />
      <fieldset>
        <legend>일할 곳</legend>
        <label className="check">
          <input
            type="radio"
            name={`${id}e`}
            checked={!here}
            onChange={() => {
              setChosen(false);
              setPick(null);
            }}
          />
          격리된 화면
        </label>
        <label className="check">
          <input
            type="radio"
            name={`${id}e`}
            checked={here}
            disabled={!pc?.on}
            onChange={() => {
              setChosen(true);
              setPick(null);
            }}
          />
          이 PC
        </label>
        {pc && !pc.on && (
          <p className="hint">
            이 PC의 프로그램을 맡기려면 <Link href="/settings/#windows">설정에서 먼저 켜</Link> 주세요.
          </p>
        )}
      </fieldset>
      {here ? (
        <>
          <fieldset className="choices">
            <legend>조작 방식</legend>
            {(["visible", "accessibility"] as const).map((k) => (
              <label key={k} className="choice">
                <input type="radio" name={`${id}m`} checked={input === k} onChange={() => setInput(k)} />
                <span>
                  {INPUT[k].label}
                  <small>{INPUT[k].note}</small>
                </span>
              </label>
            ))}
          </fieldset>
          <div className="note is-alert">
            <p>
              <b>시작하면 이 PC의 마우스와 키보드가 저절로 움직입니다.</b> 하던 일을 저장하고 손을 떼 주세요. 다시 쓰시면 바로
              멈추고, {pc?.hotkey}을 누르면 모두 중단합니다.
            </p>
            <p>
              계산기, 메모장, 파일 탐색기, 시험용 Chrome만 새 창으로 열어 씁니다. 파일은 {pc?.folder} 안에서만 다루고, 화면의 글은{" "}
              {model?.paid ? "Anthropic(Claude)" : "LG AI연구원(K-EXAONE)"}에 보냅니다.
            </p>
          </div>
        </>
      ) : (
        <fieldset>
          <legend>쓸 도구</legend>
          {(["web", "gui"] as const).map((c) => (
            <label key={c} className="check">
              <input
                type="checkbox"
                checked={caps.includes(c)}
                onChange={(e) => setCaps(e.target.checked ? [...caps, c] : caps.filter((x) => x !== c))}
              />
              {ABILITY[c]}
            </label>
          ))}
        </fieldset>
      )}
      {!here && caps.includes("web") && (
        <>
          <label htmlFor={`${id}s`}>묻지 않고 열어도 되는 사이트</label>
          <input
            id={`${id}s`}
            value={sites}
            onChange={(e) => setSites(e.target.value)}
            placeholder="weather.go.kr"
            aria-describedby={`${id}h`}
          />
          <p className="hint" id={`${id}h`}>
            쉼표로 나눠 적습니다. 여기 없는 사이트는 열기 전에 먼저 여쭙니다.
          </p>
        </>
      )}
      {models && <ModelPicker value={now} set={setPick} models={models} screen={screen} here={here} />}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <div className="row">
        <button type="submit" className="primary" disabled={busy || !goal.trim() || (!here && !caps.length)}>
          {busy ? "시작하는 중" : here ? "이 PC에서 시작하기" : "시작하기"}
        </button>
      </div>
    </form>
  );
}
