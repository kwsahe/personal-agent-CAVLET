"use client";

import { useId } from "react";
import { useApi, type Budget, type ModelInfo, type Models } from "@/lib/api";
import { EFFORT, usd, WAY } from "@/lib/words";

export type Pick = { model: string; way: "" | keyof typeof WAY; effort: string };
export const DEFAULT: Pick = { model: "auto", way: "", effort: "" };

/** "자동"이 지금 무엇을 뜻하는지. 언제나 무료이고, 이 PC의 일은 늘 K-EXAONE이 맡는다. */
export function autoOf(models: Models, here = false) {
  const m = models.models.find((x) => (here ? x.provider === "exaone" : x.id === models.auto));
  if (m?.provider === "fake")
    return { model: m, label: "자동 (연습 모드)", note: "연결된 AI 모델이 없어 연습 모드로 움직입니다." };
  if (m?.blocker)
    return {
      model: m,
      label: "자동 (무료, 지금 쓸 수 없음)",
      note: `${m.blocker.message} 유료인 Claude로 저절로 바꾸지 않습니다. 쓰려면 아래에서 직접 골라 주세요.`,
    };
  return {
    model: m,
    label: "자동 (무료)",
    note: "무료인 K-EXAONE이 맡습니다. 막히면 멈춰서 여쭙고, 유료인 Claude로 저절로 바꾸지 않습니다.",
  };
}

/** 이 모델로 이 일을 할 수 없는 이유. 할 수 있으면 null */
export function whyNot(m: ModelInfo, screen: boolean, here: boolean, way: Pick["way"]): string | null {
  if (m.blocker) return m.blocker.message;
  if (here) return m.this_pc[way || "accessibility"];
  if (screen && way && !m.modes.includes(way)) return `데스크톱을 ${WAY[way].how} 다룰 수 없습니다.`;
  return null;
}

/** 맡길 모델, 화면을 보는 방식, 사고 수준. 되지 않는 조합은 고를 수 없게 하고 이유를 적는다. */
export function ModelPicker({
  value,
  set,
  models,
  screen,
  here,
}: {
  value: Pick;
  set: (p: Pick) => void;
  models: Models;
  screen: boolean;
  here: boolean;
}) {
  const id = useId();
  const { data: budget } = useApi<Budget>("/api/budget");
  const auto = autoOf(models, here);
  const list = models.models.filter((m) => (!m.legacy && m.provider !== "fake") || m.id === value.model);
  const chosen = list.find((m) => m.id === value.model);
  const does = chosen ?? auto.model;
  const way = value.way || (here ? "accessibility" : (does?.modes[0] ?? "accessibility"));
  const limit = budget && (screen ? budget.gui_task_limit_micro : budget.task_limit_micro);

  return (
    <details className="pick">
      <summary>
        모델과 방식: {chosen ? `${chosen.label} (${chosen.paid ? "유료" : "무료"})` : auto.label}
        {screen && `, ${WAY[way].label}`}
        {value.effort && `, 사고 수준 ${EFFORT[value.effort]}`}
      </summary>

      <fieldset className="choices">
        <legend>맡길 모델</legend>
        <label className="choice">
          <input
            type="radio"
            name={`${id}m`}
            checked={value.model === "auto"}
            onChange={() => set({ ...DEFAULT, model: "auto" })}
          />
          <span>
            {auto.label}
            <small>{auto.note}</small>
          </span>
        </label>
        {list.map((m) => {
          const off = whyNot(m, screen, here, "");
          return (
            <label key={m.id} className={off ? "choice is-off" : "choice"}>
              <input
                type="radio"
                name={`${id}m`}
                checked={value.model === m.id}
                disabled={!!off}
                onChange={() => set({ ...DEFAULT, model: m.id })}
              />
              <span>
                {m.label} ({m.paid ? "유료" : "무료"})
                <small>
                  {m.best_for && `${m.best_for}. `}
                  {m.modes.includes("vision") && m.vision ? "화면 그림도 봅니다." : "화면은 글로만 다룹니다."}
                </small>
                {off && <small className="why-off">지금 고를 수 없음: {off}</small>}
              </span>
            </label>
          );
        })}
      </fieldset>

      {screen && (
        <fieldset className="choices">
          <legend>화면을 보는 방식</legend>
          {(["accessibility", "vision"] as const).map((k) => {
            const off = does ? whyNot({ ...does, blocker: null }, true, here, k) : null;
            return (
              <label key={k} className={off ? "choice is-off" : "choice"}>
                <input
                  type="radio"
                  name={`${id}w`}
                  checked={way === k}
                  disabled={!!off}
                  onChange={() => set({ ...value, way: k })}
                />
                <span>
                  {WAY[k].label}
                  <small>{WAY[k].note}</small>
                  {off && <small className="why-off">지금 고를 수 없음: {off}</small>}
                </span>
              </label>
            );
          })}
        </fieldset>
      )}

      {!!does?.efforts.length && (
        <>
          <label htmlFor={`${id}e`}>사고 수준</label>
          <select id={`${id}e`} value={value.effort} onChange={(e) => set({ ...value, effort: e.target.value })}>
            <option value="">모델 기본값{does.effort ? ` (${EFFORT[does.effort]})` : ""}</option>
            {does.efforts.map((k) => (
              <option key={k} value={k}>
                {EFFORT[k]}
              </option>
            ))}
          </select>
          <p className="hint">높을수록 오래 생각하고, 유료 모델은 그만큼 비용이 더 듭니다.</p>
        </>
      )}

      {does?.paid && budget && (
        <div className="note">
          <p>
            이 일에 많아야 {usd(limit ?? 0)}까지 쓰고, 넘으면 멈춥니다. 오늘 더 쓸 수 있는 돈은 {usd(budget.today_left_micro)}
            입니다.
          </p>
          <p>
            {!screen ? "일에 필요한 글을" : way === "vision" ? "비서가 연 화면의 그림을" : "비서가 연 화면의 글을"} Anthropic에
            보냅니다. 알아볼 수 있는 개인정보는 가리고 보냅니다.
            {does.retention_days > 0 && ` Anthropic이 이 모델과 주고받은 내용을 ${does.retention_days}일 동안 보관합니다.`}
          </p>
        </div>
      )}
    </details>
  );
}
