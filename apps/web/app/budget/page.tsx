"use client";

import Link from "next/link";
import { useState } from "react";
import { Act, Confirm, Loading } from "@/components/bits";
import { useToast } from "@/components/Shell";
import { api, useApi, type Budget } from "@/lib/api";
import { num, usd, when } from "@/lib/words";

function Reconcile({ row, done }: { row: Budget["unreconciled"][number]; done: () => Promise<void> }) {
  const [v, setV] = useState("");
  const toast = useToast();
  return (
    <li>
      <p>
        <b>{row.model}</b> {when(row.at)}, 최대 {usd(row.reserved_micro)}
      </p>
      {row.reason && <p className="hint">{row.reason}</p>}
      <div className="row">
        <label htmlFor={`u${row.id}`}>Claude Console에서 확인한 금액(달러)</label>
        <input id={`u${row.id}`} inputMode="decimal" value={v} onChange={(e) => setV(e.target.value)} placeholder="0.0000" />
        <Act
          disabled={!/^\d+(\.\d{1,6})?$/.test(v)}
          run={async () => {
            await api(`/api/budget/calls/${row.id}/reconcile`, "POST", { actual_usd: v });
            toast("확인한 금액으로 정리했습니다.");
            await done();
          }}
        >
          이 금액으로 정리
        </Act>
      </div>
    </li>
  );
}

export default function BudgetPage() {
  const toast = useToast();
  const { data: b, error, reload } = useApi<Budget>("/api/budget", 5000);
  if (!b) return <Loading error={error} retry={reload} />;
  const pct = (n: number) => `${Math.min(100, (n / b.limit_micro) * 100)}%`;
  const held = b.reserved_micro + b.unreconciled_micro;
  return (
    <div className="page">
      <h1>비용</h1>
      <p className="big">지금까지 {usd(b.settled_micro)} 썼습니다</p>
      <p className="lead">
        Claude에 쓸 수 있는 돈은 한 번에 정한 {usd(b.limit_micro)}가 전부입니다. 합계가 {usd(b.stop_micro)}에 닿으면 유료 호출을
        멈추고, 달이 바뀌어도 다시 채워지지 않습니다.
      </p>

      <div
        className="meter"
        role="img"
        aria-label={`한도 ${usd(b.limit_micro)} 중 사용 ${usd(b.settled_micro)}, 확인 중 ${usd(held)}, 자동 중단 ${usd(b.stop_micro)}`}
      >
        <i className="meter-used" style={{ width: pct(b.settled_micro) }} />
        <i className="meter-held" style={{ width: pct(held) }} />
        <i className="meter-stop" style={{ left: pct(b.stop_micro) }} />
      </div>
      <p className="meter-words">
        <span>$0</span>
        <span style={{ left: pct(b.stop_micro) }}>{usd(b.stop_micro)}에서 멈춤</span>
      </p>

      {b.block && (
        <div className="note is-alert" role="alert">
          <p>{b.block.message}</p>
          {b.block.code === "BUDGET_HOLD" && (
            <Confirm
              trigger="비용을 확인했고 다시 허용하기"
              title="유료 호출을 다시 허용할까요?"
              yes="다시 허용하기"
              run={async () => {
                await api("/api/budget/hold", "DELETE");
                toast("유료 호출을 다시 허용했습니다.");
                await reload();
              }}
            >
              <p>Claude Console의 사용량 화면과 이 화면의 금액이 맞는지 먼저 확인해 주세요. 한도는 그대로 적용됩니다.</p>
            </Confirm>
          )}
        </div>
      )}

      <dl className="facts">
        <div>
          <dt>확정된 금액</dt>
          <dd>
            {usd(b.settled_micro)}
            <small>Claude가 알려 준 사용량에 공개 단가를 곱한 값</small>
          </dd>
        </div>
        <div>
          <dt>진행 중인 호출 몫</dt>
          <dd>
            {usd(b.reserved_micro)}
            <small>호출 전에 잡아 둔 가장 큰 금액(추정)</small>
          </dd>
        </div>
        <div>
          <dt>확인 중인 금액</dt>
          <dd>
            {usd(b.unreconciled_micro)}
            <small>응답이 끊겨 실제 금액을 모르는 호출. 쓴 것으로 칩니다</small>
          </dd>
        </div>
        <div>
          <dt>더 쓸 수 있는 금액</dt>
          <dd>{usd(b.remaining_micro)}</dd>
        </div>
        <div>
          <dt>오늘 쓴 금액</dt>
          <dd>
            {usd(b.today_micro)}
            <small>
              하루 한도 {usd(b.daily_limit_micro)}, 오늘 더 쓸 수 있는 돈 {usd(b.today_left_micro)}
            </small>
          </dd>
        </div>
        <div>
          <dt>무료 모델 호출</dt>
          <dd>
            {num(b.free_calls)}번
            <small>
              {b.free_calls > 0
                ? `그 가운데 ${num(b.free_failed)}번은 답을 받지 못했습니다(${Math.round((b.free_failed / b.free_calls) * 100)}%)`
                : "아직 부르지 않았습니다"}
            </small>
          </dd>
        </div>
        <div>
          <dt>작업 하나의 한도</dt>
          <dd>
            {usd(b.task_limit_micro)} (가상 데스크톱을 쓰면 {usd(b.gui_task_limit_micro)})
          </dd>
        </div>
      </dl>

      {b.unreconciled.length > 0 && (
        <section>
          <h2>확인이 필요한 호출</h2>
          <ul className="unreconciled">
            {b.unreconciled.map((r) => (
              <Reconcile key={r.id} row={r} done={reload} />
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>모델별 사용</h2>
        {b.by_model.length === 0 ? (
          <p className="empty">아직 모델을 부른 적이 없습니다.</p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">모델</th>
                  <th scope="col">호출</th>
                  <th scope="col">실패</th>
                  <th scope="col">평균 응답</th>
                  <th scope="col">보낸 토큰</th>
                  <th scope="col">받은 토큰</th>
                  <th scope="col">비용</th>
                </tr>
              </thead>
              <tbody>
                {b.by_model.map((m) => (
                  <tr key={m.model}>
                    <th scope="row">{m.label}</th>
                    <td>{num(m.calls)}</td>
                    <td>{num(m.failed)}</td>
                    <td>{m.avg_latency_ms === null ? "기록 없음" : `${(m.avg_latency_ms / 1000).toFixed(1)}초`}</td>
                    <td>{num(m.input_tokens)}</td>
                    <td>{num(m.output_tokens)}</td>
                    <td>{m.paid ? usd(m.micro) : "무료"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section>
        <h2>개발 검증에 쓴 돈</h2>
        <p>
          기능을 시험하느라 쓴 돈입니다. 위의 합계에 들어 있고, 모두 {usd(b.dev_limit_micro)}까지만 씁니다. 지금까지{" "}
          {usd(b.dev_micro)} 썼고 {usd(Math.max(0, b.dev_limit_micro - b.dev_micro))} 남았습니다.
        </p>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">용도</th>
                <th scope="col">쓴 돈</th>
                <th scope="col">상한</th>
                <th scope="col">남은 돈</th>
              </tr>
            </thead>
            <tbody>
              {b.phase.map((p) => (
                <tr key={p.key}>
                  <th scope="row">{p.label}</th>
                  <td>{usd(p.used_micro)}</td>
                  <td>{usd(p.limit_micro)}</td>
                  <td>{usd(Math.max(0, p.limit_micro - p.used_micro))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="hint">
          이 앱이 Claude API를 부른 비용만 셉니다. 이 앱을 만드는 데 쓴 Claude Code 요금은 들어 있지 않습니다.
        </p>
      </section>

      {b.by_task.length > 0 && (
        <section>
          <h2>비용이 든 일</h2>
          <ul className="rows">
            {b.by_task.map((t) => (
              <li key={t.task_id}>
                <div>
                  <b>{t.title || "지워진 일"}</b>
                  <span>{usd(t.micro)}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="hint">
        단가표 기준일 {b.price_version}. 이 화면의 금액은 앱이 계산한 값이라 실제 청구서와 조금 다를 수 있습니다. 확실한 상한은
        Claude Console에서 선불 크레딧을 {usd(b.limit_micro)}만 넣고 자동 충전을 끄는 것입니다.{" "}
        <Link href="/settings/#models">모델 설정</Link>
      </p>
    </div>
  );
}
