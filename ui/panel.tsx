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
  preview?: string
}

type SettingsState = {
  base_url?: string
  model?: string
  reviewer_model?: string
  reviewer_base_url?: string
  temperature?: number
  round_size?: number
  batch_size?: number
  key_set?: boolean
  python?: string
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
  run?: RunState
  scores?: Record<string, any>
  hints?: Hint[]
  history?: Array<{ round?: string; human_pass?: number; persona_pass?: number; samples?: number }>
  workdir?: string
  vendor_missing?: boolean
}

const STAGE_LABEL: Record<string, string> = {
  scenarios: "发场景",
  samples: "出样本",
  lint: "静态检查",
  split: "切批次",
  review: "盲审",
  merge: "出报告",
}

const pct = (value?: number) =>
  typeof value === "number" && !Number.isNaN(value) ? `${Math.round(value * 100)}%` : "-"

export default function PersonaLoopStudioPanel(props: PluginSurfaceProps<StudioState>) {
  const { t, state } = props
  const toast = useToast()
  const safe: StudioState = state || {}
  const persona = safe.persona || {}
  const settings = safe.settings || {}
  const run = safe.run || {}
  const scores = safe.scores || {}
  const hints = Array.isArray(safe.hints) ? safe.hints : []
  const history = Array.isArray(safe.history) ? safe.history : []
  const checks = Array.isArray(persona.checks) ? persona.checks : []
  const logTail = Array.isArray(run.log_tail) ? run.log_tail : []

  const [draft, setDraft] = props.useLocalState("personaDraft", persona.preview || "")
  const [baseUrl, setBaseUrl] = props.useLocalState("baseUrl", settings.base_url || "")
  const [model, setModel] = props.useLocalState("model", settings.model || "")
  const [apiKey, setApiKey] = props.useLocalState("apiKey", "")
  const [reviewerModel, setReviewerModel] = props.useLocalState("reviewerModel", settings.reviewer_model || "")
  const [reviewerBaseUrl, setReviewerBaseUrl] = props.useLocalState("reviewerBaseUrl", settings.reviewer_base_url || "")

  const busy = run.status === "running"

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

  const currentStep = !persona.chars ? 1 : !settings.model ? 2 : busy ? 4 : scores.human_pass === undefined ? 3 : 6

  const humanPass = typeof scores.human_pass === "number" ? scores.human_pass : undefined
  const personaPass = typeof scores.persona_pass === "number" ? scores.persona_pass : undefined
  const ci = Array.isArray(scores.human_pass_ci) ? scores.human_pass_ci : undefined
  const bySplit = scores.by_split && typeof scores.by_split === "object" ? scores.by_split : {}
  // merge_reviews 的 gate 是一个「检查项 -> bool」的字典，不是单个布尔值
  const gateFails = scores.gate && typeof scores.gate === "object"
    ? Object.entries(scores.gate).filter(([, ok]) => !ok).map(([name]) => name)
    : []

  return (
    <Page
      title={t("panel.title")}
      subtitle={t("panel.subtitle")}
    >
      <Toolbar>
        <ToolbarGroup>
          <Text>
            {t("panel.status")}: <strong>{run.status || "idle"}</strong>
            {run.stage ? ` · ${STAGE_LABEL[run.stage] || run.stage}` : ""}
            {run.round ? ` · 第 ${run.round} 轮` : ""}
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
            <Field label={t("panel.model.baseUrl")}>
              <Input
                value={baseUrl}
                placeholder="https://api.deepseek.com/v1"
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
                placeholder={settings.key_set ? t("panel.model.keySet") : "sk-..."}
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
            <Tip>{t("panel.model.reviewerTip")}</Tip>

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
                })
              }
            >
              {t("panel.model.save")}
            </Button>
          </Stack>
        </Card>
      </Grid>

      <Card title={t("panel.run.title")}>
        <Stack>
          <Progress
            label={run.stage ? STAGE_LABEL[run.stage] || run.stage : t("panel.run.idle")}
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
            </ToolbarGroup>
          </Toolbar>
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
          {humanPass === undefined ? (
            <EmptyState title={t("panel.score.empty")} description={t("panel.score.emptyBody")} />
          ) : (
            <Stack>
              <KeyValue
                items={[
                  { label: t("panel.score.humanPass"), value: pct(humanPass) },
                  { label: t("panel.score.ci"), value: ci ? `${pct(ci[0])} ~ ${pct(ci[1])}` : "-" },
                  { label: t("panel.score.personaPass"), value: pct(personaPass) },
                  { label: t("panel.score.flat"), value: pct(scores.flat) },
                  { label: t("panel.score.holdoutGap"), value: pct(scores.holdout_gap) },
                  { label: t("panel.score.gate"), value: gateFails.length ? `${t("panel.score.gateFail")} · ${gateFails.length}` : t("panel.score.gatePass") },
                ]}
              />
              <Text>
                {Object.entries(bySplit).map(([split, row]: any) => (
                  <div key={split}>
                    {split}: {pct(row?.human_pass)} ({row?.n ?? 0})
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

      <Card title={t("panel.history.title")}>
        {history.length === 0 ? (
          <Text>{t("panel.history.empty")}</Text>
        ) : (
          <Stack>
            {history.map((row) => (
              <Text key={row.round}>
                {row.round} · {t("panel.stats.humanPass")} {pct(row.human_pass)} · persona {pct(row.persona_pass)} · {row.samples ?? 0} 条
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