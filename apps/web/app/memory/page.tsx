"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Act, Confirm, Loading, Switch } from "@/components/bits";
import { useStatus, useToast } from "@/components/Shell";
import { api, useApi, type Memory, type Settings } from "@/lib/api";
import { MEMORY_TYPE, when } from "@/lib/words";

type Kind = Memory["type"];

function TypeSelect({ id, value, change }: { id: string; value: Kind; change: (t: Kind) => void }) {
  return (
    <select id={id} value={value} onChange={(e) => change(e.target.value as Kind)}>
      {Object.entries(MEMORY_TYPE).map(([k, label]) => (
        <option key={k} value={k}>
          {label}
        </option>
      ))}
    </select>
  );
}

function Item({ m, changed }: { m: Memory; changed: () => Promise<void> }) {
  const toast = useToast();
  const [edit, setEdit] = useState(false);
  const [text, setText] = useState(m.content);
  const [type, setType] = useState(m.type);
  const candidate = m.status === "candidate";
  return (
    <li className={candidate ? "memory is-candidate" : "memory"}>
      {edit ? (
        <div className="memory-edit">
          <label htmlFor={`t${m.id}`}>기억할 내용</label>
          <textarea id={`t${m.id}`} rows={2} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} autoFocus />
          <label htmlFor={`k${m.id}`}>종류</label>
          <TypeSelect id={`k${m.id}`} value={type} change={setType} />
          <div className="row">
            <Act
              className="primary"
              disabled={!text.trim()}
              run={async () => {
                await api(`/api/memories/${m.id}`, "PATCH", { content: text.trim(), type });
                setEdit(false);
                toast("기억을 고쳤습니다. 예전 내용은 더 쓰지 않습니다.");
                await changed();
              }}
            >
              저장하기
            </Act>
            <button
              type="button"
              onClick={() => {
                setText(m.content);
                setType(m.type);
                setEdit(false);
              }}
            >
              그만두기
            </button>
          </div>
        </div>
      ) : (
        <p className="memory-text">{m.content}</p>
      )}
      <p className="meta">
        {MEMORY_TYPE[m.type]}, {m.origin === "user" ? "직접 말씀하신 것" : "비서가 짐작한 것"}, {when(m.updated_at)}
      </p>
      {m.source && (
        <details>
          <summary>어디서 나온 기억인지 보기</summary>
          <blockquote>{m.source.text}</blockquote>
          <Link href={`/chat/?id=${m.source.conversation_id}`}>{when(m.source.at)} 대화 열기</Link>
        </details>
      )}
      {!edit && (
        <div className="row">
          {candidate && (
            <Act
              run={async () => {
                await api(`/api/memories/${m.id}`, "PATCH", { confirmed: true });
                toast("이제 이 기억을 씁니다.");
                await changed();
              }}
            >
              맞아요, 기억해 주세요
            </Act>
          )}
          <button type="button" className="plain" onClick={() => setEdit(true)}>
            고치기
          </button>
          <Confirm
            trigger="지우기"
            title="이 기억을 지울까요?"
            yes="지우기"
            run={async () => {
              await api(`/api/memories/${m.id}`, "DELETE");
              toast("기억을 지웠습니다.");
              await changed();
            }}
          >
            <p>{m.content}</p>
            <p className="hint">되돌릴 수 없습니다. 이 내용이 담긴 예전 대화는 남지만 모델에게 다시 보내지 않습니다. 이미 만든 백업 파일에도 남습니다.</p>
          </Confirm>
        </div>
      )}
    </li>
  );
}

export default function MemoryPage() {
  const toast = useToast();
  const { refresh } = useStatus();
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQ(typed.trim()), 250);
    return () => clearTimeout(t);
  }, [typed]);
  const { data, error, reload } = useApi<Memory[]>(`/api/memories?q=${encodeURIComponent(q)}`);
  const { data: settings, setData: setSettings } = useApi<Settings>("/api/settings");
  const [text, setText] = useState("");
  const [type, setType] = useState<Kind>("preference");
  const changed = async () => {
    await reload();
    await refresh();
  };
  const patch = (key: "memory_enabled" | "memory_suggest") => async (on: boolean) =>
    setSettings(await api<Settings>("/api/settings", "PATCH", { [key]: on }));

  const asks = (data ?? []).filter((m) => m.status === "candidate");
  const kept = (data ?? []).filter((m) => m.status !== "candidate");
  return (
    <div className="page">
      <h1>기억</h1>
      <p className="lead">대화할 때 참고하는 내용입니다. 이 PC에만 저장합니다.</p>

      <label htmlFor="search">기억 찾기</label>
      <input id="search" type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="예: 답변 길이" />

      {!data && <Loading error={error} retry={reload} />}
      {data && asks.length > 0 && (
        <section>
          <h2>맞는지 확인해 주세요</h2>
          <p className="hint">비서가 짐작한 내용입니다. 확인하시기 전에는 사실로 쓰지 않습니다.</p>
          <ul className="memories">
            {asks.map((m) => (
              <Item key={m.id} m={m} changed={changed} />
            ))}
          </ul>
        </section>
      )}
      {data && (kept.length > 0 || asks.length === 0) && (
        <section>
          <h2>
            기억하는 것 <span className="h-count">{kept.length}</span>
          </h2>
          {kept.length === 0 && (
            <p className="empty">
              {q ? `‘${q}’에 맞는 기억이 없습니다.` : "아직 기억이 없습니다. 대화에서 “기억해 줘”라고 말하거나 아래에 직접 적어 주세요."}
            </p>
          )}
          <ul className="memories">
            {kept.map((m) => (
              <Item key={m.id} m={m} changed={changed} />
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>직접 적어 두기</h2>
        <form className="slip" onSubmit={(e) => e.preventDefault()}>
          <label htmlFor="new">기억할 내용</label>
          <textarea id="new" rows={2} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} />
          <label htmlFor="newtype">종류</label>
          <TypeSelect id="newtype" value={type} change={setType} />
          <p className="hint">비밀번호, 카드번호, 인증번호는 저장하지 않습니다.</p>
          <div className="row">
            <Act
              className="primary"
              disabled={!text.trim()}
              run={async () => {
                await api("/api/memories", "POST", { content: text.trim(), type });
                setText("");
                toast("기억했습니다.");
                await changed();
              }}
            >
              기억하기
            </Act>
          </div>
        </form>
      </section>

      {settings && (
        <section>
          <h2>기억 설정</h2>
          <Switch
            on={settings.memory_enabled}
            label="대화에서 기억 쓰기"
            hint="끄면 저장한 기억을 참고하지 않고 새로 기억하지도 않습니다. 저장한 내용은 그대로 남습니다."
            change={patch("memory_enabled")}
          />
          <Switch
            on={settings.memory_suggest}
            label="비서가 기억할 만한 것을 제안하기"
            hint="제안한 내용은 확인하시기 전까지 사실로 쓰지 않습니다."
            change={patch("memory_suggest")}
          />
          <p>
            <a href="/api/memories/export" download>
              기억 전체를 파일로 내려받기
            </a>
          </p>
        </section>
      )}
    </div>
  );
}
