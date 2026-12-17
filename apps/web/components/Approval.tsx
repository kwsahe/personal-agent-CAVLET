"use client";

import { useEffect, useState } from "react";
import { api, messageOf, type ApprovalInfo } from "@/lib/api";
import { span } from "@/lib/words";

/** 당신의 결정이 필요할 때만 나오는 결재 칸. 승인하면 도장이 찍힌다. */
export function Approval({ info, done }: { info: ApprovalInfo; done: () => void }) {
  const [stamp, setStamp] = useState<"" | "approve" | "reject">("");
  const [error, setError] = useState("");
  const [left, setLeft] = useState(() => Date.parse(info.expires_at) - Date.now());
  useEffect(() => {
    const t = setInterval(() => setLeft(Date.parse(info.expires_at) - Date.now()), 1000);
    return () => clearInterval(t);
  }, [info.expires_at]);

  async function decide(decision: "approve" | "reject") {
    setStamp(decision);
    setError("");
    try {
      await api(`/api/approvals/${info.id}/decision`, "POST", { decision });
      // 도장이 찍힌 것을 볼 시간을 준 뒤 다음 상태로 넘어간다.
      setTimeout(done, 700);
    } catch (e) {
      setStamp("");
      setError(messageOf(e));
    }
  }

  const { title, target, details = {}, reason, risk } = info.summary;
  const rows = Object.entries(details);
  return (
    <section className="approval" aria-label="승인 요청">
      <div className="approval-body">
        <h3>{title ?? "이 일을 해도 될까요?"}</h3>
        {target && <p className="approval-target">{target}</p>}
        {rows.length > 0 && (
          <dl>
            {rows.map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{String(v) || "(비어 있음)"}</dd>
              </div>
            ))}
          </dl>
        )}
        <p className="approval-why">
          {reason} {risk === "HIGH" && "실행한 뒤에는 되돌릴 수 없습니다."}
        </p>
        {left > 0 ? (
          <div className="row">
            <button type="button" className="seal" disabled={!!stamp} onClick={() => decide("approve")}>
              승인하기
            </button>
            <button type="button" disabled={!!stamp} onClick={() => decide("reject")}>
              거절하기
            </button>
            <span className="hint">{span(left)} 안에 정하지 않으면 실행하지 않습니다</span>
          </div>
        ) : (
          <p className="hint">시간이 지나 실행하지 않았습니다.</p>
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </div>
      <div className="stampbox" aria-hidden="true">
        <span>승인</span>
        <div>{stamp && <b className={stamp === "approve" ? "stamp" : "stamp is-no"}>{stamp === "approve" ? "승인" : "거절"}</b>}</div>
      </div>
    </section>
  );
}
