"use client";

import { useId, useRef, useState } from "react";
import { api, messageOf, type Proposal } from "@/lib/api";
import { ABILITY } from "@/lib/words";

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
        capabilities: caps,
        domains: caps.includes("web") ? sites.split(/[\s,]+/).filter(Boolean) : [],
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
      {caps.includes("web") && (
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
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <div className="row">
        <button type="submit" className="primary" disabled={busy || !goal.trim() || !caps.length}>
          {busy ? "시작하는 중" : "시작하기"}
        </button>
      </div>
    </form>
  );
}
