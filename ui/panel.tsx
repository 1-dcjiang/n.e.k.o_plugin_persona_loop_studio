import {
  Page,
  Card,
  Grid,
  Stack,
  Text,
  Tip,
  Warning,
  Alert,
  Progress,
  StatCard,
  KeyValue,
  Divider,
  Textarea,
  Input,
  Field,
  Button,
  Toolbar,
  ToolbarGroup,
  RefreshButton,
  CodeBlock,
  Steps,
  Step,
  EmptyState,
  useToast,
  useEffect,
} from "@neko/plugin-ui"
import type { PluginSurfaceProps } from "@neko/plugin-ui"

type PersonaCheck = {
  code?: string
  level?: "error" | "warn" | "info"
  title?: string
  hint?: string
  evidence?: string
}

type PersonaState = {
  chars?: number
  score?: number
  checks?: PersonaCheck[]
  version?: number
  text?: string
  preview?: string
}

type SettingsState = {
  base_url?: string
  backend?: string
  model?: string
  reviewer_model?: string
  reviewer_base_url?: string
  temperature?: number
  round_size?: number
  batch_size?: number
  key_set?: boolean
  key_from_env?: boolean
  reviewer_key_set?: boolean
  python?: string
  brief_chars?: number
  review_mode?: "briefed" | "human-only"
}

type RunState = {
  status?: string
  stage?: string
  progress?: number
  round?: number | null
  error?: string
  log_tail?: string[]
}

type Hint = {
  tag?: string
  name?: string
  symptom?: string
  fix?: string
  cause?: string
  count?: number
}

type StudioState = {
  persona?: PersonaState
  settings?: SettingsState
  brief?: { text?: string; chars?: number }
  run?: RunState
  scores?: Record<string, any>
  hints?: Hint[]
  sample_lint?: { flags?: string[]; moves?: Array<{ move?: string; share?: number }>; samples?: number }
  human_check?: {
    round?: string
    against?: string
    asked?: number
    has_page?: boolean
    answered?: number
    pairs?: { new?: number; old?: number; same?: number; p?: number; verdict?: string }
    singles?: { pass?: number; fail?: number; estimated?: number }
    says?: string[]
    report?: string
  }
  history?: Array<{ round?: string; human_pass?: number; persona_pass?: number; samples?: number; review_mode?: string }>
  resume?: { blocked?: boolean; reason?: string }
  workdir?: string
  final_done?: boolean
  vendor_missing?: boolean
}

const hostOf = (url?: string) => {
  if (!url) return ""
  try {
    return new URL(url).host.toLowerCase()
  } catch {
    return ""
  }
}

const pct = (value?: number) =>
  typeof value === "number" && !Number.isNaN(value) ? `${Math.round(value * 100)}%` : "-"

export default function PersonaLoopStudioPanel(props: PluginSurfaceProps<StudioState>) {
  const { t, state } = props
  // 宿主的 t() 缺键时会原样返回 key；这里显式兜底，避免界面上出现 panel.xxx
  const tr = (key: string, fallback: string) => {
    const value = t(key)
    return !value || value === key ? fallback : value
  }
  const toast = useToast()
  const safe: StudioState = state || {}
  const persona = safe.persona || {}
  const settings = safe.settings || {}
  const run = safe.run || {}
  const scores = safe.scores || {}
  const hints = Array.isArray(safe.hints) ? safe.hints : []
  const sampleLint = safe.sample_lint || {}
  const human = safe.human_check || {}
  const hcPairs = human.pairs || {}
  const hcSingles = human.singles || {}
  const hcSays = Array.isArray(human.says) ? human.says : []
  const hcScored = typeof human.answered === "number"
  const lintFlags = Array.isArray(sampleLint.flags) ? sampleLint.flags : []
  const lintMoves = Array.isArray(sampleLint.moves) ? sampleLint.moves : []
  const history = Array.isArray(safe.history) ? safe.history : []
  const checks = Array.isArray(persona.checks) ? persona.checks : []
  const logTail = Array.isArray(run.log_tail) ? run.log_tail : []

  // 全量人设：不能用 preview 当初始值，否则长人设一保存就被截断
  const [draft, setDraft] = props.useLocalState("personaDraft", persona.text || "")
  const [baseUrl, setBaseUrl] = props.useLocalState("baseUrl", settings.base_url || "")
  const [model, setModel] = props.useLocalState("model", settings.model || "")
  const [apiKey, setApiKey] = props.useLocalState("apiKey", "")
  const [reviewerModel, setReviewerModel] = props.useLocalState("reviewerModel", settings.reviewer_model || "")
  const [reviewerBaseUrl, setReviewerBaseUrl] = props.useLocalState("reviewerBaseUrl", settings.reviewer_base_url || "")
  const [reviewerKey, setReviewerKey] = props.useLocalState("reviewerKey", "")
  const [brief, setBrief] = props.useLocalState("briefDraft", safe.brief?.text || "")
  const [hcAnswers, setHcAnswers] = props.useLocalState("hcAnswers", "")

  const busy = run.status === "running"

  // useLocalState 只吃首次渲染的值：状态晚到时编辑框会是空的，这里补一次
  useEffect(() => {
    if (!draft && persona.text) setDraft(persona.text)
  }, [persona.text])

  const call = async (id: string, payload?: Record<string, unknown>) => {
    try {
      await props.api.call(id, payload || {})
      await props.api.refresh()
      return true
    } catch (error: any) {
      toast.error(error?.message ? error.message : String(error))
      return false
    }
  }

  const stageLabel = (stage?: string) => (stage ? tr(`panel.stage.${stage}`, stage) : "")
  const splitLabel = (split: string) => tr(`panel.split.${split}`, split)
  const statusLabel = (status?: string) => (status ? tr(`panel.state.${status}`, status) : "")
  const currentStep = !persona.chars ? 1 : !settings.model ? 2 : busy ? 4 : scores.human_pass === undefined ? 3 : 6

  const humanPass = typeof scores.human_pass === "number" ? scores.human_pass : undefined
  const personaPass = typeof scores.persona_pass === "number" ? scores.persona_pass : undefined
  const ci = Array.isArray(scores.human_pass_ci) ? scores.human_pass_ci : undefined
  const bySplit = scores.by_split && typeof scores.by_split === "object" ? scores.by_split : {}
  // merge_reviews 的 gate 是一个「检查项 -> bool」的字典，不是单个布尔值
  const gateFails = scores.gate && typeof scores.gate === "object"
    ? Object.entries(scores.gate).filter(([, ok]) => !ok).map(([name]) => name)
    : []

  const reviewerBase = reviewerBaseUrl || settings.reviewer_base_url || ""
  const samplingHost = hostOf(baseUrl || settings.base_url)
  const reviewerHost = hostOf(reviewerBase)
  const crossVendor = Boolean(reviewerHost && samplingHost && reviewerHost !== samplingHost)
  const reviewerKeyMissing = crossVendor && !settings.reviewer_key_set && !reviewerKey.trim()
  // 出样本走 Anthropic 格式时，审稿仍在同一个地址上会 400：界面上先说清楚
  const backendMode = settings.backend || "openai"
  const backendNeedsReviewer = backendMode === "anthropic" && !reviewerBase.trim()
  const humanOnly = settings.review_mode === "human-only"
  // 成绩要按「跑这一轮时」的模式来看：事后补了 brief 不会让旧成绩变可信
  const roundHumanOnly = scores.review_mode === "human-only"
  const resumeBlocked = safe.resume?.blocked === true

  return (
    <Page
      title={t("panel.title")}
      subtitle={t("panel.subtitle")}
    >
      <Toolbar>
        <ToolbarGroup>
          <Text>
            {t("panel.status")}: <strong>{statusLabel(run.status || "idle")}</strong>
            {run.stage ? ` · ${stageLabel(run.stage)}` : ""}
            {run.round ? ` · ${t("panel.run.round", { n: run.round })}` : ""}
          </Text>
        </ToolbarGroup>
        <ToolbarGroup>
          <RefreshButton>{t("panel.refresh")}</RefreshButton>
        </ToolbarGroup>
      </Toolbar>

      {safe.vendor_missing ? (
        <Warning>{t("panel.vendorMissing")}</Warning>
      ) : null}

      {run.error ? <Alert tone="danger">{run.error}</Alert> : null}

      <Grid cols={4}>
        <StatCard label={t("panel.stats.personaScore")} value={persona.score ?? 0} />
        <StatCard label={t("panel.stats.personaChars")} value={persona.chars ?? 0} />
        <StatCard label={t("panel.stats.humanPass")} value={humanPass !== undefined ? pct(humanPass) : "-"} />
        <StatCard label={t("panel.stats.scored")} value={scores.scored ?? 0} />
      </Grid>

      <Card title={t("panel.steps.title")}>
        <Steps>
          <Step index="1" title={t("panel.steps.persona")}>
            <Text>{t("panel.steps.personaBody")}</Text>
          </Step>
          <Step index="2" title={t("panel.steps.model")}>
            <Text>{t("panel.steps.modelBody")}</Text>
          </Step>
          <Step index="3" title={t("panel.steps.samples")}>
            <Text>{t("panel.steps.samplesBody")}</Text>
          </Step>
          <Step index="4" title={t("panel.steps.review")}>
            <Text>{t("panel.steps.reviewBody")}</Text>
          </Step>
          <Step index="5" title={t("panel.steps.fix")}>
            <Text>{t("panel.steps.fixBody")}</Text>
          </Step>
          <Step index="6" title={t("panel.steps.again")}>
            <Text>{t("panel.steps.againBody")}</Text>
          </Step>
        </Steps>
        <Tip>{t("panel.steps.current", { step: currentStep })}</Tip>
      </Card>

      <Grid cols={2}>
        <Card title={t("panel.persona.title")}>
          <Stack>
            <Field label={t("panel.persona.label")}>
              <Textarea
                value={draft}
                rows={14}
                placeholder={t("panel.persona.placeholder")}
                onChange={(event: any) => setDraft(event?.target?.value ?? event ?? "")}
              />
            </Field>
            <Button
              tone="primary"
              disabled={busy}
              onClick={() => call("save_persona", { text: draft })}
            >
              {t("panel.persona.save")}
            </Button>

            <Divider />

            {checks.length === 0 ? (
              <EmptyState title={t("panel.persona.clean")} description={t("panel.persona.cleanBody")} />
            ) : (
              <Stack>
                {checks.map((check) => (
                  <Alert key={check.code} tone={check.level === "error" ? "danger" : check.level === "warn" ? "warning" : "info"}>
                    <strong>{check.title}</strong>
                    <br />
                    {check.hint}
                    {check.evidence ? (
                      <>
                        <br />
                        <em>{check.evidence}</em>
                      </>
                    ) : null}
                  </Alert>
                ))}
              </Stack>
            )}
          </Stack>
        </Card>

        <Card title={t("panel.model.title")}>
          <Stack>
            <Field label={t("panel.model.backend")}>
              <select
                value={backendMode}
                disabled={busy}
                style={{ width: "100%", padding: "6px 8px" }}
                onChange={(event: any) => call("save_settings", { backend: event?.target?.value ?? "openai" })}
              >
                <option value="openai">{t("panel.model.backendOpenai")}</option>
                <option value="anthropic">{t("panel.model.backendAnthropic")}</option>
              </select>
            </Field>
            {backendNeedsReviewer ? <Warning>{t("panel.model.backendNeedsReviewer")}</Warning> : null}
            <Field label={t("panel.model.baseUrl")}>
              <Input
                value={baseUrl}
                placeholder={backendMode === "anthropic" ? "https://api.anthropic.com/v1" : "https://api.deepseek.com/v1"}
                onChange={(event: any) => setBaseUrl(event?.target?.value ?? event ?? "")}
              />
            </Field>
            <Field label={t("panel.model.model")}>
              <Input
                value={model}
                placeholder="deepseek-chat"
                onChange={(event: any) => setModel(event?.target?.value ?? event ?? "")}
              />
            </Field>
            <Field label={t("panel.model.key")}>
              <Input
                value={apiKey}
                type="password"
                placeholder={
                  settings.key_set
                    ? settings.key_from_env
                      ? t("panel.model.keyFromEnv")
                      : t("panel.model.keySet")
                    : "sk-..."
                }
                onChange={(event: any) => setApiKey(event?.target?.value ?? event ?? "")}
              />
            </Field>

            <Divider />

            <Field label={t("panel.model.reviewerModel")}>
              <Input
                value={reviewerModel}
                placeholder={t("panel.model.reviewerHint")}
                onChange={(event: any) => setReviewerModel(event?.target?.value ?? event ?? "")}
              />
            </Field>
            <Field label={t("panel.model.reviewerBaseUrl")}>
              <Input
                value={reviewerBaseUrl}
                placeholder={t("panel.model.sameAsBase")}
                onChange={(event: any) => setReviewerBaseUrl(event?.target?.value ?? event ?? "")}
              />
            </Field>
            <Field label={t("panel.model.reviewerKey")}>
              <Input
                value={reviewerKey}
                type="password"
                placeholder={settings.reviewer_key_set ? t("panel.model.keySet") : "sk-..."}
                onChange={(event: any) => setReviewerKey(event?.target?.value ?? event ?? "")}
              />
            </Field>
            <Tip>{t("panel.model.reviewerTip")}</Tip>
            {reviewerKeyMissing ? <Warning>{t("panel.model.reviewerKeyNeeded")}</Warning> : null}

            <Divider />

            <Field label={t("panel.model.brief")}>
              <Textarea
                value={brief}
                rows={6}
                placeholder={t("panel.model.briefPlaceholder")}
                onChange={(event: any) => setBrief(event?.target?.value ?? event ?? "")}
              />
            </Field>
            <Tip>{t("panel.model.briefTip")}</Tip>
            <Tip>{t("panel.model.clearHint")}</Tip>

            <Button
              tone="primary"
              disabled={busy}
              onClick={() =>
                call("save_settings", {
                  base_url: baseUrl,
                  model,
                  api_key: apiKey,
                  reviewer_model: reviewerModel,
                  reviewer_base_url: reviewerBaseUrl,
                  reviewer_api_key: reviewerKey,
                  brief,
                })
              }
            >
              {t("panel.model.save")}
            </Button>
            <Text>{t("panel.model.privacy")}</Text>
          </Stack>
        </Card>
      </Grid>

      <Card title={t("panel.run.title")}>
        <Stack>
          <Progress
            label={run.stage ? stageLabel(run.stage) : t("panel.run.idle")}
            value={run.progress || 0}
          />
          <Toolbar>
            <ToolbarGroup>
              <Button tone="success" disabled={busy} onClick={() => call("run_round", { final: false })}>
                {t("panel.run.start")}
              </Button>
              <Button tone="danger" disabled={!busy} onClick={() => call("cancel_run")}>
                {t("panel.run.stop")}
              </Button>
            </ToolbarGroup>
            <ToolbarGroup>
              <Button tone="neutral" onClick={() => call("open_folder")}>
                {t("panel.run.openFolder")}
              </Button>
              <Button tone="neutral" disabled={busy} onClick={() => call("run_round", { fresh: true })}>
                {t("panel.run.discard")}
              </Button>
            </ToolbarGroup>
          </Toolbar>
          {resumeBlocked ? <Warning>{safe.resume?.reason || t("panel.run.discardTip")}</Warning> : null}
          <Text>{t("panel.run.costHint", { n: settings.round_size ?? 120 })}</Text>

          {logTail.length > 0 ? (
            <CodeBlock language="text">{logTail.join("\n")}</CodeBlock>
          ) : (
            <Text>{t("panel.run.noLog")}</Text>
          )}
        </Stack>
      </Card>

      <Grid cols={2}>
        <Card title={t("panel.score.title")}>
          {roundHumanOnly ? (
            <Warning>{t("panel.score.roundHumanOnly")}</Warning>
          ) : humanOnly ? (
            <Warning>{t("panel.score.humanOnlyWarn")}</Warning>
          ) : null}
          {humanPass === undefined ? (
            <EmptyState title={t("panel.score.empty")} description={t("panel.score.emptyBody")} />
          ) : (
            <Stack>
              <KeyValue
                items={[
                  { label: t("panel.score.humanPass"), value: pct(humanPass) },
                  { label: t("panel.score.ci"), value: ci ? `${pct(ci[0])} ~ ${pct(ci[1])}` : "-" },
                  {
                    label: t("panel.score.personaPass"),
                    value: humanOnly || roundHumanOnly ? t("panel.score.notJudged") : pct(personaPass),
                  },
                  { label: t("panel.score.flat"), value: pct(scores.flat) },
                  { label: t("panel.score.holdoutGap"), value: pct(scores.holdout_gap) },
                  {
                    label: t("panel.score.gate"),
                    value: roundHumanOnly
                      ? `${t("panel.score.gatePass")} · ${t("panel.score.gateNotJudged")}`
                      : gateFails.length
                        ? `${t("panel.score.gateFail")} · ${gateFails.length}`
                        : t("panel.score.gatePass"),
                  },
                ]}
              />
              <Text>
                {Object.entries(bySplit).map(([split, row]: any) => (
                  <div key={split}>
                    {splitLabel(split)}: {pct(row?.human_pass)} ({row?.n ?? 0})
                  </div>
                ))}
              </Text>
            </Stack>
          )}
        </Card>

        <Card title={t("panel.hints.title")}>
          {hints.length === 0 ? (
            <EmptyState title={t("panel.hints.empty")} description={t("panel.hints.emptyBody")} />
          ) : (
            <Stack>
              {hints.map((hint) => (
                <Alert key={hint.tag} tone="warning">
                  <strong>
                    {hint.name}（{hint.tag}）· {hint.count}
                  </strong>
                  <br />
                  {hint.symptom}
                  <br />
                  <strong>{t("panel.hints.fix")}</strong> {hint.fix}
                  <br />
                  <em>{t("panel.hints.cause")}{hint.cause}</em>
                </Alert>
              ))}
            </Stack>
          )}
        </Card>
      </Grid>

      <Card title={t("panel.lint.title")}>
        {lintFlags.length === 0 && lintMoves.length === 0 ? (
          <EmptyState title={t("panel.lint.empty")} description={t("panel.lint.emptyBody")} />
        ) : (
          <Stack>
            <Text>{t("panel.lint.tip", { n: sampleLint.samples ?? 0 })}</Text>
            {lintFlags.map((flag) => (
              <Alert key={flag} tone="info">
                {flag}
              </Alert>
            ))}
            {lintMoves.length > 0 ? (
              <Text>
                {t("panel.lint.moves")}{" "}
                {lintMoves.map((move) => `${move.move} ${pct(move.share)}`).join(" · ")}
              </Text>
            ) : null}
          </Stack>
        )}
      </Card>

      <Card title={t("panel.human.title")}>
        <Stack>
          <Text>{t("panel.human.tip")}</Text>
          {hcScored || human.has_page ? (
            <KeyValue
              items={[
                {
                  label: t("panel.human.round"),
                  value: human.against ? `${human.round} vs ${human.against}` : human.round || "-",
                },
                {
                  label: t("panel.human.answered"),
                  value: `${human.answered ?? 0} / ${human.asked ?? 0}`,
                },
                ...(hcPairs.new !== undefined || hcPairs.old !== undefined
                  ? [
                      {
                        label: t("panel.human.pairs"),
                        value: `${hcPairs.new ?? 0} : ${hcPairs.old ?? 0} · p=${hcPairs.p ?? "-"}${
                          hcPairs.verdict ? ` · ${hcPairs.verdict}` : ""
                        }`,
                      },
                    ]
                  : []),
                ...(hcSingles.pass !== undefined || hcSingles.fail !== undefined
                  ? [
                      {
                        label: t("panel.human.singles"),
                        value: `${hcSingles.pass ?? 0} / ${(hcSingles.pass ?? 0) + (hcSingles.fail ?? 0)}${
                          hcSingles.estimated !== undefined ? ` · ${pct(hcSingles.estimated)}` : ""
                        }`,
                      },
                    ]
                  : []),
              ]}
            />
          ) : (
            <EmptyState title={t("panel.human.empty")} description={t("panel.human.emptyBody")} />
          )}

          {hcSays.length > 0 ? (
            <Stack>
              {hcSays.map((say) => (
                <Text key={say}>{say}</Text>
              ))}
            </Stack>
          ) : null}

          <Toolbar>
            <ToolbarGroup>
              <Button
                tone={human.has_page ? "neutral" : "primary"}
                disabled={busy}
                onClick={() => call("human_check", { again: hcScored })}
              >
                {hcScored ? t("panel.human.remake") : t("panel.human.make")}
              </Button>
              <Button tone="neutral" disabled={!human.has_page} onClick={() => call("open_human_check")}>
                {t("panel.human.open")}
              </Button>
            </ToolbarGroup>
            <ToolbarGroup>
              <Button
                tone="success"
                disabled={!human.has_page || !hcAnswers.trim()}
                onClick={async () => {
                  const res = await call("score_human_check", { answers: hcAnswers })
                  if (res) setHcAnswers("")
                }}
              >
                {t("panel.human.score")}
              </Button>
            </ToolbarGroup>
          </Toolbar>

          <Field label={t("panel.human.answers")}>
            <Textarea
              value={hcAnswers}
              rows={4}
              placeholder={t("panel.human.answersPlaceholder")}
              onChange={(event: any) => setHcAnswers(event?.target?.value ?? event ?? "")}
            />
          </Field>
          <Tip>{t("panel.human.handoff")}</Tip>
        </Stack>
      </Card>

      <Card title={t("panel.history.title")}>
        {history.length === 0 ? (
          <Text>{t("panel.history.empty")}</Text>
        ) : (
          <Stack>
            {history.map((row) => (
              <Text key={row.round}>
                {row.round} · {t("panel.stats.humanPass")} {pct(row.human_pass)} ·{" "}
                {t("panel.score.personaPass")}{" "}
                {row.review_mode === "human-only" ? t("panel.score.notJudged") : pct(row.persona_pass)} ·{" "}
                {t("panel.history.samples", { n: row.samples ?? 0 })}
              </Text>
            ))}
          </Stack>
        )}
        <Divider />
        <Text>
          {t("panel.history.workdir")} <code>{safe.workdir || "-"}</code>
        </Text>
      </Card>
    </Page>
  )
}