"use client";

import { useRef, useState } from "react";
import { api, messageOf, useApi, type Models } from "@/lib/api";
import { autoOf } from "./ModelPicker";
import { useStatus } from "./Shell";

type Sent = { conversation_id: string; task_id: string };

/** 말을 거는 곳. 실패하면 쓴 글을 지우지 않고, 다시 보내도 같은 일이 두 번 생기지 않는다. */
export function Composer({
  conversation,
  big,
  text,
  setText,
  sent,
}: {
  conversation?: string;
  big?: boolean;
  text: string;
  setText: (t: string) => void;
  sent: (r: Sent) => void;
}) {
  const { status } = useStatus();
  const { data: models } = useApi<Models>("/api/models");
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = useRef("");

  async function send() {
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true);
    setError("");
    key.current ||= crypto.randomUUID();
    try {
      const body = { message, conversation_id: conversation, model: model || undefined };
      const r = await api<Sent>("/api/chat", "POST", body, key.current);
      key.current = "";
      setText("");
      sent(r);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className={`composer${big ? " is-big" : ""}`}
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <label htmlFor="message" className="hidden">
        맡길 일이나 하고 싶은 말
      </label>
      <textarea
        id="message"
        value={text}
        rows={big ? 4 : 2}
        maxLength={8000}
        autoFocus
        placeholder={big ? "예: 기상청 홈페이지에서 내일 서울 날씨를 확인해 줘" : "이어서 말하기"}
        onChange={(e) => {
          setText(e.target.value);
          key.current = "";
        }}
        onKeyDown={(e) => {
          // 한글을 조합하는 동안의 Enter 는 글자를 완성하는 키다.
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void send();
          }
        }}
      />
      <div className="composer-foot">
        <label>
          <span className="hidden">답할 모델</span>
          <select value={model || models?.choice || "auto"} onChange={(e) => setModel(e.target.value)}>
            <option value="auto">{models ? autoOf(models).label : "자동"}</option>
            {models?.models
              .filter((m) => !m.legacy || m.id === models.choice)
              .map((m) => (
                <option key={m.id} value={m.id} disabled={!!m.blocker}>
                  {m.label}
                  {m.blocker ? " (지금 쓸 수 없음)" : m.paid ? " (유료)" : ""}
                </option>
              ))}
          </select>
        </label>
        <span className="hint">Shift+Enter로 줄 바꾸기</span>
        <button type="submit" className="primary" disabled={busy || !text.trim() || status?.emergency_stop}>
          {busy ? "보내는 중" : "보내기"}
        </button>
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
