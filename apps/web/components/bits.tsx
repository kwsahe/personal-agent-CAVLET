"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import { messageOf } from "@/lib/api";

/** 비서의 글. 그림은 불러오지 않고, 링크는 새 창에서 연다. */
export function Prose({ text }: { text: string }) {
  return (
    <div className="prose">
      <Markdown
        disallowedElements={["img"]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
        }}
      >
        {text
          // 목록 바로 아래 줄이 목록의 일부로 붙지 않게 한다
          .replace(/^((?:[-*•]|\d+\.) .*)\n(?!\s|[-*•] |\d+\. )/gm, "$1\n\n")
          // 한 줄씩 적은 글이 한 문단으로 붙지 않게 한다
          .replace(/([^\n])\n(?=[^\n])/g, "$1  \n")}
      </Markdown>
    </div>
  );
}

/** 누르는 동안 잠기고, 실패하면 바로 아래에 이유를 보여 준다. */
export function Act({
  run,
  children,
  className,
  disabled,
  busy = "처리하는 중",
}: {
  run: () => Promise<unknown>;
  children: ReactNode;
  className?: string;
  disabled?: boolean;
  busy?: string;
}) {
  const [on, setOn] = useState(false);
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => void (alive.current = false);
  }, []);
  return (
    <span className="act">
      <button
        type="button"
        className={className}
        disabled={disabled || on}
        onClick={async () => {
          setOn(true);
          setError("");
          try {
            await run();
          } catch (e) {
            if (alive.current) setError(messageOf(e));
          } finally {
            if (alive.current) setOn(false);
          }
        }}
      >
        {on ? busy : children}
      </button>
      {error && (
        <span className="field-error" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}

/** 되돌릴 수 없는 일을 하기 전에 한 번 더 묻는다. */
export function Confirm({
  trigger,
  title,
  children,
  yes,
  run,
}: {
  trigger: string;
  title: string;
  children?: ReactNode;
  yes: string;
  run: () => Promise<unknown>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button type="button" className="plain is-danger" onClick={() => ref.current?.showModal()}>
        {trigger}
      </button>
      <dialog ref={ref} aria-label={title}>
        <h2>{title}</h2>
        {children}
        <div className="row">
          <Act
            className="danger"
            run={async () => {
              await run();
              ref.current?.close();
            }}
          >
            {yes}
          </Act>
          <button type="button" onClick={() => ref.current?.close()}>
            그만두기
          </button>
        </div>
      </dialog>
    </>
  );
}

export function Switch({
  on,
  label,
  hint,
  change,
}: {
  on: boolean;
  label: string;
  hint?: string;
  change: (on: boolean) => Promise<unknown>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <label className="switch">
      <input
        type="checkbox"
        role="switch"
        checked={on}
        disabled={busy}
        onChange={async (e) => {
          setBusy(true);
          setError("");
          try {
            await change(e.target.checked);
          } catch (x) {
            setError(messageOf(x));
          } finally {
            setBusy(false);
          }
        }}
      />
      <span>
        {label}
        {hint && <small>{hint}</small>}
        {error && (
          <small className="field-error" role="alert">
            {error}
          </small>
        )}
      </span>
    </label>
  );
}

export function Loading({ error, retry }: { error: string | null; retry: () => void }) {
  return error ? (
    <p className="empty" role="alert">
      {error}{" "}
      <button type="button" className="plain" onClick={retry}>
        다시 읽기
      </button>
    </p>
  ) : (
    <p className="empty">읽어 오는 중</p>
  );
}
