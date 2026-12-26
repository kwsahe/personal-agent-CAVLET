"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, method = "GET", body?: unknown, key?: string): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, {
      method,
      headers: { "content-type": "application/json", ...(key ? { "idempotency-key": key } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("OFFLINE", "비서 프로그램과 연결되지 않습니다. 프로그램이 켜져 있는지 확인해 주세요.");
  }
  if (r.ok) return (r.status === 204 ? undefined : await r.json()) as T;
  const e = await r.json().catch(() => null);
  throw new ApiError(e?.error?.code ?? `HTTP_${r.status}`, e?.error?.message ?? "요청을 처리하지 못했습니다.");
}

export const messageOf = (e: unknown) => (e instanceof Error ? e.message : "알 수 없는 문제가 생겼습니다.");

/** 주소를 읽고, every 밀리초마다 다시 읽는다. 화면이 가려져 있으면 쉰다. */
export function useApi<T>(path: string | null, every = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  const reload = useCallback(async () => {
    if (!path) return;
    const turn = ++latest.current;
    try {
      const d = await api<T>(path);
      if (turn === latest.current) {
        setData(d);
        setError(null);
      }
    } catch (e) {
      if (turn === latest.current) setError(messageOf(e));
    }
  }, [path]);

  useEffect(() => {
    setData(null);
    setError(null);
    void reload();
    if (!every) return;
    const t = setInterval(() => {
      if (!document.hidden) void reload();
    }, every);
    return () => clearInterval(t);
  }, [reload, every]);

  return { data, setData, error, reload };
}

// ── 서버가 주는 모양 ───────────────────────────────────────────

export type Status = {
  assistant_name: string;
  timezone: string;
  state: "idle" | "working" | "approval" | "done";
  practice: boolean;
  emergency_stop: boolean;
  windows_control: boolean;
  worker_alive: boolean;
  active_tasks: number;
  waiting_approval: number;
  memory_candidates: number;
  notices: { kind: string; text: string }[];
};

export type TaskBrief = {
  id: string;
  kind: "chat" | "work";
  title: string;
  goal: string;
  capabilities: ("web" | "gui")[];
  domains: string[];
  status: string;
  status_detail: string;
  error_code: string | null;
  conversation_id: string | null;
  model: string | null;
  model_choice: string;
  environment: "docker" | "windows";
  input_mode: "visible" | "accessibility";
  screen_mode: "" | "accessibility" | "vision";
  effort: string;
  elapsed_ms: number;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
};

export type ApprovalInfo = {
  id: string;
  tool: string;
  summary: {
    title?: string;
    target?: string;
    details?: Record<string, unknown>;
    reason?: string;
    risk?: string;
  };
  expires_at: string;
};

export type Check = { name: string; ok: boolean; detail: string };

export type Task = TaskBrief & {
  result: {
    text: string;
    checks?: Check[];
    pages?: { url: string; title: string; accessed_at: string; quote: string }[];
    partial?: boolean;
  } | null;
  memories: { id: string; content: string }[];
  progress: {
    model_calls: number;
    model_limit: number;
    actions: number;
    action_limit: number;
    program: string | null;
    refused: number;
  };
  approval: ApprovalInfo | null;
  files: { id: string; name: string; size: number }[];
  screen: { id: string; size: [number, number]; at: string } | null;
  can_control: boolean;
  cost: { settled_micro: number; held_micro: number; limit_micro: number };
  calls: {
    model: string;
    reason: string | null;
    status: string;
    micro: number | null;
    latency_ms: number | null;
    masked: Record<string, number> | null;
    at: string;
  }[];
};

export type TaskEvent = { seq: number; type: string; at: string; payload: Record<string, unknown> };

export type Proposal = { title: string; goal: string; capabilities: ("web" | "gui")[]; domains: string[] };

export type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "note";
  content: string;
  meta: { task_id?: string; kind?: string; failed?: boolean; proposal?: Proposal };
  created_at: string;
  memories: { id: string; content: string | null }[];
};

export type Conversation = { id: string; title: string; messages: ChatMessage[]; tasks: TaskBrief[] };

export type Memory = {
  id: string;
  type: "preference" | "semantic" | "episodic" | "procedural";
  content: string;
  origin: "user" | "inferred";
  confidence: number;
  confirmed: boolean;
  status: "active" | "candidate";
  created_at: string;
  updated_at: string;
  source_kind: string;
  source: { conversation_id: string; text: string; at: string } | null;
};

export type Blocker = { code: string; message: string; setup: boolean } | null;

export type ModelInfo = {
  id: string;
  provider: string;
  label: string;
  note: string;
  best_for: string;
  paid: boolean;
  vision: boolean;
  modes: ("accessibility" | "vision")[];
  efforts: string[];
  effort: string | null;
  retention_days: number;
  legacy: boolean;
  this_pc: { accessibility: string | null; vision: string | null };
  blocker: Blocker;
};

export type FirstCheck = {
  at: string;
  ok: boolean;
  console: "waiting" | "match" | "mismatch";
  requested: string;
  answered?: string;
  text?: string;
  error?: string;
  input_tokens?: number;
  output_tokens?: number;
  cache_tokens?: number;
  latency_ms?: number;
  micro?: number | null;
};

/** Console 금액을 맞춰 보기 전에 Haiku 비교 시험에만 주는 임시 허락. */
export type Trial = {
  active: boolean;
  until: string | null;
  ended_at: string | null;
  why: string | null;
  used_micro: number;
  limit_micro: number;
  task_limit_micro: number;
};

export type Models = {
  choice: string;
  /** 지금 "자동"이 맡길 모델. K-EXAONE을 쓰지 않으면 유료 모델이거나 연습 모드일 수 있다. */
  auto: string;
  models: ModelInfo[];
  claude: {
    api_key: boolean;
    allow_live_api: boolean;
    provider: boolean;
    consent: boolean;
    opus_consent: boolean;
    first_check: FirstCheck | null;
    trial: Trial;
  };
  exaone: {
    usage_mode: string;
    consent: { at: string } | null;
    hold: { code: string; reason: string } | null;
    key: { expires_on: string; days_left: number; exact: boolean; expired: boolean; warn: boolean; invalid: boolean } | null;
    limits: Record<string, { limit: number; remaining: number } | string> | null;
    docs: { at?: string; free?: boolean; error: string | null } | null;
    check: { at: string; tools: boolean; structured: boolean; items: { name: string; ok: boolean; detail: string }[] } | null;
    verified: boolean;
    pages: Record<string, string>;
  };
};

export type Settings = {
  assistant_name: string;
  allowed_domains: string[];
  memory_enabled: boolean;
  memory_suggest: boolean;
  model_choice: string;
  live_consent: boolean;
  login_sites: string[];
  login_open: boolean;
  timezone: string;
  workspace: string;
  screens: { count: number; days: number };
  capabilities: { web: boolean; gui: boolean };
  windows: { available: boolean; on: boolean; capture: boolean; folder: string; hotkey: string };
  limits: {
    model_calls: number;
    gui_model_calls: number;
    actions: number;
    gui_actions: number;
    windows_actions: number;
    minutes: number;
    gui_minutes: number;
    windows_minutes: number;
  };
};

export type Budget = {
  limit_micro: number;
  stop_micro: number;
  settled_micro: number;
  reserved_micro: number;
  unreconciled_micro: number;
  remaining_micro: number;
  today_micro: number;
  today_left_micro: number;
  daily_limit_micro: number;
  task_limit_micro: number;
  gui_task_limit_micro: number;
  dev_micro: number;
  dev_limit_micro: number;
  phase: { key: string; label: string; used_micro: number; limit_micro: number }[];
  free_calls: number;
  free_failed: number;
  by_model: {
    model: string;
    label: string;
    paid: boolean;
    calls: number;
    failed: number;
    avg_latency_ms: number | null;
    micro: number;
    input_tokens: number;
    output_tokens: number;
  }[];
  by_task: { task_id: string; micro: number; title: string }[];
  unreconciled: { id: string; model: string; reserved_micro: number; reason: string | null; at: string }[];
  block: { code: string; message: string } | null;
  price_version: string;
};
