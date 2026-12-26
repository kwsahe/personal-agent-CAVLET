"use client";

import { useEffect, useState } from "react";
import { Act, Confirm, Loading, Switch } from "@/components/bits";
import { autoOf } from "@/components/ModelPicker";
import { useStatus, useToast } from "@/components/Shell";
import { api, useApi, type FirstCheck, type Models, type Settings, type Trial } from "@/lib/api";
import { num, when } from "@/lib/words";

// 1초 한도는 앱이 간격을 두고 지키며, 부른 직후에는 늘 0으로 보이므로 화면에 적지 않는다
const WINDOW: Record<string, string> = { minute: "1분", day: "하루" };

function Step({ ok, optional, children }: { ok: boolean; optional?: boolean; children: React.ReactNode }) {
  return (
    <li className={ok ? "step is-ok" : "step"}>
      <b>{ok ? "됨" : optional ? "선택" : "필요"}</b>
      <div>{children}</div>
    </li>
  );
}

function Exaone({ m, set }: { m: Models; set: (m: Models) => void }) {
  const x = m.exaone;
  const toast = useToast();
  const off = m.models.find((k) => k.provider === "exaone")?.blocker;
  return (
    <div className="provider">
      <h3>K-EXAONE (무료)</h3>
      <p>
        {off
          ? off.message
          : x.verified
            ? "쓸 수 있습니다. 모델을 따로 고르지 않으면 이 모델이 맡습니다."
            : "연결 확인만 마치면 쓸 수 있습니다."}
      </p>
      <ol className="steps">
        <Step ok={!!x.key && !x.key.expired && !x.key.invalid}>
          API 키를 이 PC의 <code>.env</code> 파일에 직접 적습니다. <code>EXAONE_API_KEY=</code> 뒤에 키를 붙이고{" "}
          <code>MODEL_PROVIDER=auto</code>인지 확인한 다음 프로그램을 다시 시작합니다. 채팅이나 이 화면에는 키를 적지 마세요.
          {x.key && (
            <p className="hint">
              {x.key.invalid
                ? "이 키는 거절되었습니다. 새 키로 바꿔 주세요."
                : x.key.expired
                  ? `${x.key.expires_on}에 만료되었습니다.`
                  : `${x.key.expires_on}에 만료됩니다(${x.key.days_left}일 남음).`}
              {!x.key.exact && " 발급일을 몰라 이 키를 처음 본 날부터 센 날짜입니다. 실제로는 더 일찍 만료될 수 있습니다."}
            </p>
          )}
        </Step>
        <Step ok={!!x.consent}>
          이용 조건을 확인합니다.
          {x.consent ? (
            <p className="hint">{when(x.consent.at)}에 확인했습니다.</p>
          ) : (
            <>
              <ul className="terms">
                <li>나 혼자 쓰는 비상업 용도로만 씁니다.</li>
                <li>다른 사람의 개인정보는 보내지 않습니다. 앱이 걸러 내지만 호칭 없이 적힌 이름은 알아보지 못할 수 있습니다.</li>
                <li>
                  LG AI연구원이 입력과 결과를 학습에 쓸 수 있습니다. 원하지 않으면 EXAONE 사이트의 계정 설정에서 거부할 수
                  있습니다.
                </li>
                <li>유료로 바뀐 것이 확인되면 앱이 스스로 호출을 멈춥니다.</li>
              </ul>
              <p>
                <a href={x.pages.terms} target="_blank" rel="noreferrer noopener">
                  이용약관 읽기
                </a>
              </p>
              <Act
                disabled={x.usage_mode !== "personal"}
                busy="공식 페이지 확인하는 중"
                run={async () => {
                  set(await api<Models>("/api/models/exaone/consent", "POST"));
                  toast("이용 조건을 확인했습니다.");
                }}
              >
                조건을 읽었고 동의합니다
              </Act>
            </>
          )}
        </Step>
        <Step ok={x.verified}>
          실제로 연결해 봅니다. 글, 도구 사용, 정해진 형식의 답을 하나씩 시험합니다(무료 호출 최대 4번).
          {x.check && (
            <ul className="checks">
              {x.check.items.map((c) => (
                <li key={c.name}>
                  <b>{c.ok ? "통과" : "부족"}</b> {c.name}: {c.detail}
                </li>
              ))}
            </ul>
          )}
          <Act
            disabled={!!off}
            busy="확인하는 중"
            run={async () => {
              set(await api<Models>("/api/models/exaone/check", "POST"));
            }}
          >
            {x.check ? "다시 연결 확인" : "연결 확인"}
          </Act>
        </Step>
      </ol>
      {x.limits && (
        <p className="hint">
          남은 호출:{" "}
          {Object.entries(x.limits)
            .flatMap(([k, v]) =>
              typeof v === "string" || !WINDOW[k] ? [] : [`${WINDOW[k]}에 ${num(v.limit)}번 중 ${num(v.remaining)}번`],
            )
            .join(", ")}
        </p>
      )}
      {x.docs?.at && (
        <p className="hint">
          {when(x.docs.at)}에 공식 페이지를 확인했습니다.{" "}
          {x.docs.free ? "무료 제공 중입니다." : "무료 제공 문구를 찾지 못했습니다."}{" "}
          <a href={x.pages.changelog} target="_blank" rel="noreferrer noopener">
            공지 보기
          </a>
        </p>
      )}
      {x.consent && (
        <Act
          className="plain is-danger"
          run={async () => {
            set(await api<Models>("/api/models/exaone/consent", "DELETE"));
            toast("K-EXAONE을 껐습니다.");
          }}
        >
          K-EXAONE 끄기
        </Act>
      )}
    </div>
  );
}

function Claude({ m, set, reload }: { m: Models; set: (m: Models) => void; reload: () => Promise<void> }) {
  const c = m.claude;
  const off = m.models.find((k) => k.provider === "claude")?.blocker;
  const ready = c.api_key && c.allow_live_api && c.provider;
  return (
    <div className="provider">
      <h3>Claude (유료)</h3>
      <p>{off ? off.message : "쓸 수 있습니다. 일을 맡길 때 직접 고르면 이 모델이 맡습니다."}</p>
      <ol className="steps">
        <Step ok={c.api_key}>
          API 키를 이 PC의 <code>.env</code> 파일에 직접 적습니다(<code>ANTHROPIC_API_KEY=</code>).
        </Step>
        <Step ok={c.allow_live_api && c.provider}>
          같은 파일에서 유료 호출을 켭니다(<code>ALLOW_LIVE_API=true</code>, <code>MODEL_PROVIDER=auto</code>). 모두 적은 뒤
          프로그램을 다시 시작합니다.
        </Step>
        <Step ok={c.consent}>
          유료 사용을 허락합니다. 앱은 누적 $45에서 멈추지만 실제 청구까지 보증하지는 못합니다. Claude Console에서 이 비서 전용
          작업 공간의 한도를 $50로 두고 자동 충전을 꺼 주세요. 앱은 그 설정을 대신 확인할 수 없습니다.
          <Switch
            on={c.consent}
            label="Claude Console의 지출 한도와 자동 충전을 확인했고, 돈을 쓰는 것을 허락합니다"
            hint={ready ? undefined : "허락해도 위의 두 가지가 갖춰지기 전에는 호출하지 않습니다."}
            change={async (on) => {
              await api("/api/settings", "PATCH", { live_consent: on });
              await reload();
            }}
          />
        </Step>
        <Step ok={c.first_check?.console === "match"}>
          가장 저렴한 모델을 한 번만 불러 봅니다(1센트도 들지 않습니다). 앱이 계산한 요금이 Claude Console과 맞는지 확인하기
          전에는 유료 시험을 더 하지 않습니다.
          {c.first_check && <FirstCall r={c.first_check} set={set} />}
          {c.first_check?.ok && c.first_check.console === "waiting" && <HaikuTrial t={c.trial} off={!!off} set={set} />}
          {!(c.first_check?.micro != null && c.first_check.console === "waiting") && (
            <Act
              disabled={!!off}
              busy="불러 보는 중"
              run={async () => set(await api<Models>("/api/models/claude/check", "POST"))}
            >
              {c.first_check ? "다시 불러 보기" : "한 번 불러 보기"}
            </Act>
          )}
        </Step>
        <Step ok={c.opus_consent} optional>
          Opus 5.6을 쓰려면 보관 조건에 따로 동의해야 합니다. 쓰지 않으면 켜지 않아도 됩니다.
          <Switch
            on={c.opus_consent}
            label="Anthropic이 Opus 5.6과 주고받은 내용을 30일 동안 보관하는 것에 동의합니다"
            hint="다른 Claude 모델에는 필요하지 않습니다. 언제든 다시 끌 수 있습니다."
            change={async (on) => {
              await api("/api/settings", "PATCH", { opus_consent: on });
              await reload();
            }}
          />
        </Step>
      </ol>
    </div>
  );
}

/** Console 금액을 기다리는 동안 Haiku 비교 시험만 따로 허락한다. 범위와 금액은 서버가 지킨다. */
function HaikuTrial({ t, off, set }: { t: Trial; off: boolean; set: (m: Models) => void }) {
  const toast = useToast();
  const usd = (micro: number, digits = 2) => `$${(micro / 1_000_000).toFixed(digits)}`;
  const ask = (method: "POST" | "DELETE", done: string) => async () => {
    set(await api<Models>("/api/models/claude/trial", method));
    toast(done);
  };
  return (
    <>
      <h4>기다리는 동안 Haiku 비교 시험만 허락하기</h4>
      <p>
        Haiku 5.5가 가상 데스크톱을 글로 읽고 푸는 비교 시험에만 돈을 쓰게 합니다. 지금까지 쓴 것을 모두 더해 최대{" "}
        {usd(t.limit_micro)}, 시험 하나에 최대 {usd(t.task_limit_micro)}입니다. 다른 모델과 평소에 맡기는 일에는 쓰지 않습니다.
      </p>
      <p className="hint">
        지금까지 {usd(t.used_micro, 4)}를 썼고, 다시 허락해도 이 금액은 0으로 돌아가지 않습니다. 허락은 시험이 끝나거나 취소되면
        바로 끝납니다. 그대로 두어도 2시간 뒤에 끝납니다.
      </p>
      {t.active && t.until ? (
        <>
          <p role="status">
            <b>허락한 상태입니다.</b> {when(t.until)}에 저절로 끝납니다.
          </p>
          <Act run={ask("DELETE", "Haiku 비교 시험 허락을 거두었습니다.")}>허락 거두기</Act>
        </>
      ) : (
        <>
          {t.ended_at && (
            <p className="hint">
              지난 허락은 {when(t.ended_at)}에 끝났습니다. {t.why}
            </p>
          )}
          <Act disabled={off} run={ask("POST", "Haiku 비교 시험을 허락했습니다.")}>
            Haiku 비교 시험 허락하기
          </Act>
        </>
      )}
    </>
  );
}

/** 첫 호출의 결과. 요금은 사람이 Claude Console 과 맞춰 본다. */
function FirstCall({ r, set }: { r: FirstCheck; set: (m: Models) => void }) {
  const error = !r.ok && (
    <p className="why-off">
      {when(r.at)}: {r.error}
    </p>
  );
  if (r.micro == null) return error;
  const say = (result: FirstCheck["console"]) => async () =>
    set(await api<Models>("/api/models/claude/console", "POST", { result }));
  return (
    <>
      {error}
      <dl className="facts">
        <div>
          <dt>답</dt>
          <dd>
            {r.text}
            <small>
              {when(r.at)}, {((r.latency_ms ?? 0) / 1000).toFixed(1)}초
            </small>
          </dd>
        </div>
        <div>
          <dt>부른 모델과 답한 모델</dt>
          <dd>
            {r.requested} / {r.answered}
          </dd>
        </div>
        <div>
          <dt>토큰</dt>
          <dd>
            보냄 {num(r.input_tokens ?? 0)}, 받음 {num(r.output_tokens ?? 0)}, 캐시 {num(r.cache_tokens ?? 0)}
          </dd>
        </div>
        <div>
          <dt>앱이 계산한 요금</dt>
          <dd>${(r.micro / 1_000_000).toFixed(6)}</dd>
        </div>
      </dl>
      {r.console === "waiting" ? (
        <>
          <p>
            <a href="https://platform.claude.com/spending/api-usage" target="_blank" rel="noreferrer noopener">
              Claude Console의 사용량 화면
            </a>
            에서 토큰과 금액이 같은지 봐 주세요. 늦게 나타날 수 있습니다. 그때까지는 ‘검증 대기’로 둡니다.
          </p>
          <div className="row">
            <Act className="primary" run={say("match")}>
              같습니다
            </Act>
            <Act run={say("mismatch")}>다릅니다</Act>
          </div>
        </>
      ) : (
        <p className="hint">
          {r.console === "match" ? "Claude Console과 같은 것을 확인했습니다." : "Claude Console과 달라 유료 호출을 멈췄습니다."}
        </p>
      )}
    </>
  );
}

export default function SettingsPage() {
  const toast = useToast();
  const { refresh } = useStatus();
  const { data: s, setData, error, reload } = useApi<Settings>("/api/settings");
  const { data: models, setData: setModels, reload: reloadModels } = useApi<Models>("/api/models");
  const { data: desktop, reload: recheck } = useApi<{ ready: boolean; message: string }>("/api/system/desktop");
  const [name, setName] = useState<string | null>(null);
  const [sites, setSites] = useState<string | null>(null);
  const [login, setLogin] = useState("");

  // 다른 화면에서 #models 로 왔을 때, 내용이 그려진 다음에 그 자리로 간다.
  const ready = !!s && !!models;
  useEffect(() => {
    if (ready && location.hash) document.querySelector(location.hash)?.scrollIntoView();
  }, [ready]);
  // 로그인 창을 닫으면 화면도 바뀌어야 한다.
  const open = s?.login_open;
  useEffect(() => {
    if (!open) return;
    const t = setInterval(() => void reload(), 3000);
    return () => clearInterval(t);
  }, [open, reload]);

  if (!s || !models) return <Loading error={error} retry={reload} />;
  const patch = async (body: Partial<Settings>) => setData(await api<Settings>("/api/settings", "PATCH", body));

  return (
    <div className="page">
      <h1>설정</h1>

      <section>
        <h2>비서 이름</h2>
        <label htmlFor="name">화면과 대화에서 쓸 이름</label>
        <div className="row">
          <input id="name" maxLength={30} value={name ?? s.assistant_name} onChange={(e) => setName(e.target.value)} />
          <Act
            disabled={!name?.trim() || name.trim() === s.assistant_name}
            run={async () => {
              await patch({ assistant_name: name!.trim() });
              setName(null);
              toast("이름을 바꿨습니다.");
              await refresh();
            }}
          >
            이름 바꾸기
          </Act>
        </div>
      </section>

      <section id="models">
        <h2>AI 모델</h2>
        <fieldset className="choices">
          <legend>새로 맡기는 일에 쓸 모델</legend>
          {[
            { id: "auto", ...autoOf(models), blocker: null },
            ...models.models.filter((k) => !k.legacy || k.id === models.choice),
          ].map((m) => (
            <label key={m.id} className={m.blocker ? "choice is-off" : "choice"}>
              <input
                type="radio"
                name="model"
                checked={models.choice === m.id}
                disabled={!!m.blocker}
                onChange={async () => {
                  await patch({ model_choice: m.id });
                  await reloadModels();
                }}
              />
              <span>
                {m.label}
                <small>{m.note}</small>
                {"best_for" in m && m.best_for && <small>잘하는 일: {m.best_for}</small>}
                {m.blocker && <small className="why-off">지금 쓸 수 없음: {m.blocker.message}</small>}
              </span>
            </label>
          ))}
        </fieldset>
        <p className="hint">직접 고른 모델은 앱이 마음대로 바꾸지 않습니다. 그 모델을 쓸 수 없으면 일을 멈추고 여쭙니다.</p>
        <Exaone m={models} set={setModels} />
        <Claude m={models} set={setModels} reload={reloadModels} />
      </section>

      <section>
        <h2>언제나 열어도 되는 사이트</h2>
        <label htmlFor="sites">한 줄에 하나씩</label>
        <textarea
          id="sites"
          rows={4}
          value={sites ?? s.allowed_domains.join("\n")}
          placeholder={"weather.go.kr\nko.wikipedia.org"}
          onChange={(e) => setSites(e.target.value)}
        />
        <p className="hint">
          비서는 여기 적힌 사이트만 묻지 않고 엽니다. 글을 보내거나 파일을 내려받는 일은 여기 있어도 늘 먼저 여쭙니다.
        </p>
        <Act
          disabled={sites === null}
          run={async () => {
            await patch({ allowed_domains: sites!.split(/[\s,]+/).filter(Boolean) });
            setSites(null);
            toast("사이트 목록을 저장했습니다.");
          }}
        >
          사이트 목록 저장
        </Act>
      </section>

      <section>
        <h2>로그인이 필요한 사이트</h2>
        <p>비서만 쓰는 브라우저 창을 이 PC에 엽니다. 거기서 직접 로그인하고 창을 닫으면 비서가 그 로그인을 이어서 씁니다.</p>
        <p className="hint">
          비밀번호와 인증번호는 앱이 읽거나 저장하지 않습니다. 로그인한 사이트의 내용은 K-EXAONE에 보내지 않습니다.
        </p>
        {s.login_sites.length > 0 && <p>로그인해 둔 사이트: {s.login_sites.join(", ")}</p>}
        {s.login_open ? (
          <p className="note" role="status">
            로그인 창이 열려 있습니다. 다 하시면 그 창을 닫아 주세요.
          </p>
        ) : (
          <>
            <label htmlFor="login">사이트 주소</label>
            <div className="row">
              <input id="login" value={login} onChange={(e) => setLogin(e.target.value)} placeholder="naver.com" />
              <Act
                disabled={!login.trim()}
                run={async () => {
                  await api("/api/system/login", "POST", { url: login.trim() });
                  setLogin("");
                  await reload();
                }}
              >
                로그인 창 열기
              </Act>
            </div>
            {s.login_sites.length > 0 && (
              <Confirm
                trigger="저장된 로그인 모두 지우기"
                title="저장된 로그인을 모두 지울까요?"
                yes="모두 지우기"
                run={async () => {
                  await api("/api/system/login", "DELETE");
                  toast("저장된 로그인을 지웠습니다.");
                  await reload();
                }}
              >
                <p>{s.login_sites.join(", ")}에서 로그아웃됩니다. 다시 쓰려면 새로 로그인해야 합니다.</p>
              </Confirm>
            )}
          </>
        )}
      </section>

      <section>
        <h2>가상 데스크톱</h2>
        <p>비서가 프로그램 창을 다룰 때 쓰는 격리된 화면입니다. 따로 고르지 않으면 늘 여기서 일합니다.</p>
        <p>
          <b>{desktop ? (desktop.ready ? "준비됨" : "준비되지 않음") : "확인하는 중"}</b>
          {desktop && !desktop.ready && <>: {desktop.message}</>}
        </p>
        <Act run={recheck} busy="확인하는 중">
          다시 확인
        </Act>
      </section>

      <section id="windows">
        <h2>이 PC 다루기</h2>
        <p>
          비서가 이 PC의 마우스와 키보드로 프로그램을 직접 다룹니다. 켜 두어도 일을 맡길 때 ‘이 PC’를 고른 일에만 쓰고, 프로그램을
          다시 시작하면 꺼집니다.
        </p>
        <ul className="terms">
          <li>
            계산기, 메모장, 파일 탐색기, 로그인하지 않은 시험용 Chrome만 새 창으로 열어 씁니다. 열어 두신 창은 읽지 않습니다.
          </li>
          <li>파일은 {s.windows.folder} 안에서만 만들고, 이미 있는 파일은 덮어쓰지 않습니다.</li>
          <li>마우스나 키보드를 쓰시면 바로 멈춥니다. {s.windows.hotkey}은 하던 일을 모두 중단하고 이 기능도 끕니다.</li>
          <li>
            비서가 연 창에 보이는 글은 고른 모델의 회사(기본은 K-EXAONE의 LG AI연구원, Claude를 고르면 Anthropic)에 보냅니다.
            비밀번호 칸의 내용은 읽지 않습니다.
          </li>
        </ul>
        <ol className="steps">
          <Step ok={s.windows.available}>
            이 PC의 <code>.env</code> 파일에 <code>ENABLE_HOST_CONTROL=true</code>를 적고 프로그램을 다시 시작합니다.
          </Step>
          <Step ok={s.windows.on}>
            이번에 쓸지 정합니다.
            <Switch
              on={s.windows.on}
              label="위의 내용을 확인했고, 비서가 이 PC를 다루는 것을 허락합니다"
              hint={s.windows.available ? undefined : "위의 설정을 먼저 마쳐야 켤 수 있습니다."}
              change={async (on) => {
                setData(await api<Settings>("/api/settings", "PATCH", { windows_control: on }));
                await refresh();
              }}
            />
          </Step>
        </ol>
        <Switch
          on={s.windows.capture}
          label="비서가 연 창의 그림을 작업 화면에 보여 주기"
          hint="비서가 연 창 하나만 찍어 이 PC에 보관합니다. 모델에는 보내지 않습니다."
          change={async (on) => setData(await api<Settings>("/api/settings", "PATCH", { windows_capture: on }))}
        />
      </section>

      <section>
        <h2>작업 화면 그림</h2>
        <p>
          비서가 일하면서 본 화면을 이 PC에 {s.screens.days}일 동안 두고, 그 뒤에는 저절로 지웁니다. 지금 {num(s.screens.count)}
          장이 있습니다.
        </p>
        {s.screens.count > 0 && (
          <Confirm
            trigger="지금 모두 지우기"
            title="작업 화면 그림을 지울까요?"
            yes="모두 지우기"
            run={async () => {
              const r = await api<{ deleted: number; settings: Settings }>("/api/system/screens", "DELETE");
              setData(r.settings);
              toast(
                r.deleted
                  ? `화면 그림 ${num(r.deleted)}장을 지웠습니다.`
                  : "아직 끝나지 않은 작업의 그림만 있어 지우지 않았습니다.",
              );
            }}
          >
            <p>끝난 작업에서 본 화면이 사라지고 되돌릴 수 없습니다. 하고 있는 작업의 그림과 결과 파일은 남습니다.</p>
          </Confirm>
        )}
      </section>

      <section>
        <h2>정해진 한도와 위치</h2>
        <p className="hint">설정 파일(.env)에서 바꿀 수 있습니다.</p>
        <dl className="facts">
          <div>
            <dt>작업 폴더</dt>
            <dd>{s.workspace}</dd>
          </div>
          <div>
            <dt>시간대</dt>
            <dd>{s.timezone}</dd>
          </div>
          <div>
            <dt>웹 작업 하나</dt>
            <dd>
              {s.limits.minutes}분, 행동 {s.limits.actions}번, 모델 호출 {s.limits.model_calls}번까지
            </dd>
          </div>
          <div>
            <dt>가상 데스크톱 작업 하나</dt>
            <dd>
              {s.limits.gui_minutes}분, 행동 {s.limits.gui_actions}번, 모델 호출은 K-EXAONE {s.limits.gui_model_calls}번,
              Claude {s.limits.model_calls}번까지
            </dd>
          </div>
          <div>
            <dt>이 PC를 다루는 작업 하나</dt>
            <dd>
              {s.limits.windows_minutes}분, 행동 {s.limits.windows_actions}번, 모델 호출 {s.limits.model_calls}번까지
            </dd>
          </div>
        </dl>
      </section>

      <section>
        <h2>PC가 켜져 있어야 일합니다</h2>
        <p>
          비서는 이 PC 안에서 움직입니다. PC가 꺼지거나 절전 상태가 되면 일을 멈춥니다. 다시 켜고 프로그램을 시작하면 하던 곳부터
          이어 갑니다.
        </p>
      </section>
    </div>
  );
}
