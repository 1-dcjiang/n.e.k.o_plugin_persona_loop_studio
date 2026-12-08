# 人设调校台 · persona_loop_studio

**中文** · [English](./README.en.md)

把 [persona-loop](https://github.com/Eas00000n/persona-loop) 的「盲测 → 打分 → 改人设 → 复测」流程，做成 N.E.K.O 插件市场里可以装的一个**向导面板**。

## 为什么是开发工具，不是运行期插件

| | 运行期插件 | 这里的选择 |
| --- | --- | --- |
| `passive` | false，等 Agent 调用 | **true**，Agent 永远不把它当工具 |
| 注册 `llm_tool` | 会 | **不会** |
| 注入系统提示 / 监听消息 | 常见 | **不会**，一个事件都不订阅 |
| 什么时候工作 | 用户聊天时 | **只有你打开面板点按钮时** |
| 作用对象 | 她的行为 | 她的**人设文件** |

调人设这件事天然是离线的：要跑几十上百条样本、要花几分钟、要你自己判断改哪一句。塞进对话流只会让她在聊天中途莫名其妙地开始评测自己。所以这个插件是工作台，不是她的能力。

## 它做了什么

```
人设 ──▶ 静态体检（不花钱，秒出）
        └─▶ 发场景 ──▶ 并发出样本 ──▶ 切批次
                                       ├─▶ 盲审（另一个模型，看不到人设）
                                       └─▶ 二次意见（算审稿人自己的一致率）
                                              │
                       标签聚合 ──▶ 病根与处方 ──▶ 你改一句 ──▶ 复测
```

- **静态体检**：11 条确定性规则，专挑「必然出戏」的写法（助手词、绝对化、没有台词样例、人设自身用 markdown 导致回复带列表……）。
- **盲审**：审稿模型只拿到 `batch-NN.md`（对方说什么 + 她回什么）和一份 **brief**（她应该是谁）；拿不到人设原文、拿不到上一轮分数。判据是上游 `references/review-rubric.md` 全文内联进系统提示，不要求模型去「读文件」。
- **病根与处方**：26 个标签每个都对应「表现 / 该动人设哪一句 / 常见根因」，不是给个分数就完事。
- **防刷分**：场景有 lock 文件，用过的不会再抽；改完人设换新场景复测。

### 0.2.1 把真人盲测接进面板

上游 `human_check.py` 是「把人放到回复面前」的那一步：同一句话、两轮的回复并排，侧别随机；外加一批单条判「像不像真人」。0.2.1 只接 `make` + 粘贴答案 + `score`，**不接 `serve`**——那是起一个本地 HTTP 服务、阻塞等人答完，面板里挂一个两小时的进程不值当。页面在 `post` 为空时自带「下载结果文件 / 复制结果」，`file://` 打开就能答完并导出。

面板新增「真人盲测」卡片：

1. **生成盲测页**：给最新一轮出题，自动带 `--against` 上一个已评分的轮次（默认 24 组对比 + 16 条单条；没有上一轮就是 30 条单条）。产物在 `rN/human-check/{check.html,key.json,page.json}`。
2. **打开盲测页**：用系统默认浏览器打开；只允许打开运行目录里的页面，别的路径直接拒绝。
3. **按答案评分**：把页面结束时给的结果文件内容（或「复制结果」的文本）贴进面板，跑 `score`，读回 `result.json`：对比题的 p 值与 `newer / older / no difference`、单条通过率、「审稿过了但真人没过」的比例，以及上游 `says` 的原始结论。

同一轮只留一份答案：已有 `answers.jsonl` 时再生成会被拦下，改走「重新出一套」（旧目录改名 `human-check-N` 归档）。粘贴的答案原文落到 `human-check/answers-upload.json`，`--answers` 用的是这个文件，不经 shell、不改写。

另外把 `vendor` 里五个脚本的可执行位补成上游的 `100755`（`gen_samples` / `lint_samples` / `make_scenarios` / `merge_reviews` / `split_batches`；`human_check.py` 仍是 `100644`）。内容 blob 与上游逐个相同，这次只动 index 里的模式位——Windows 的 `core.filemode=false` 让普通 `chmod` 进不了 git，得走 `git update-index --chmod=+x`。`tests/test_core.py` 加了一条断言盯住这六个模式，免得下次整目录替换又丢掉。

测试 74 → 90（14 条编排层 + 2 条 vendor 契约）。除了单测，还有一条真实端到端：临时目录造两轮样本 → `make` 出 24 对比 + 16 单条 → 伪造一份答案 → `score` 出 p 值与结论 → 面板快照读回。

### 0.2.0 跟上了上游的三次改进

上游 `Eas00000n/persona-loop` 在 2026-12-07 又推了三个提交，这一版把 `vendor` 快照从 `1707689` 整目录换到 `9446167`（21 个文件，逐 blob 校验 0 处不一致）：

- `0f0acf5` 出样本支持 Anthropic 格式
- `8cb5a49` 统计「重复动作」：同一种招换不同措辞也算重复，更新 rubric 与人设模板
- `9446167` 真人盲测：`scripts/human_check.py` + `assets/human-check.html`（把两版回复打乱放人面前，盲选哪边更像人）

面板上能看到的变化：

1. **出样本接口格式可选**（模型卡片第一项）：`openai` 走 `/chat/completions`，`anthropic` 走 `/messages`（Claude 与转发它的网关）。选 `anthropic` 时必须单独填审稿地址——审稿只发 OpenAI 格式的请求，打过去只会 400，所以开跑前就拦下。
2. **新增「本轮机械统计」卡片**：把 `lint_samples.py` 的 `flags` 和新的 `moves`（`asks-why` / `either-or` / `bounce-back` / `invite-more` / `soothe` / `steps` / `echo`）摊在面板上。以前这些只写进 `rN/lint.json`，没人会去看。
3. **续跑记录接口格式**：`run_meta.json` 多一个 `backend`，换了格式再续跑会被拦下（同一模型名在两种接口格式下不一定是同一个东西），提示「放弃旧轮重开」。

还没接进面板的上游能力（脚本都随包，可以直接在 `vendor/persona-loop/` 下用）：

- `human_check.py serve`：起本地服务、边答边收。0.2.1 接的是 `make` + 粘贴答案这条离线路径，`serve` 不接。
- `gen_samples.py --vary / --vary-seed`：在请求时追加说明以复刻线上包装。面板暂不传。

### 0.1.4 修掉的事

1. **补 brief 不再逼你丢掉已出的样本**（0.1.3 引入的体验回归）：brief 只影响审稿。现在只有「这一轮已经出过判词」时才拦；一份判词都没有时直接按新 brief 放行，整轮记为 `briefed`，样本与批次都复用。换审稿模型同理。
2. **换地址不换 Key 会被拒绝**：`base_url` / `reviewer_base_url` 的主机变了、而这次保存没给新 Key，整次保存被拒（只想清空旧 Key 就填 `-`）——不再把 A 家的 Key 发给 B 家。同主机下改路径不受影响。
3. **接口地址已带 `/chat/completions` 时不再重复追加**：以前会拼成 `.../chat/completions/chat/completions`，返回 404 还被当成不可重试的致命错误。
4. **判词改为原子写入，跳过前校验 id 集合**：先写 `.tmp` 再 `replace`；已有判词文件如果 id 与批次对不上（上次写到一半被杀），当残片重判，而不是当完整判词跳过。
5. **`length` 规则认得更宽**：「控制在两句话以内」「每次回复很短」这类写法不再被误报；提示里注明「按关键词判断，命不中不代表没写」。
6. **`poll` 的 `llm_result_fields` 改成 `["run"]`**：返回的是整份快照，进度在 `run` 下面，之前声明的 `status` / `progress` 在返回值里对不上。

升级提示：0.1.2 及更早留下的未完成轮次，`run_meta.json` 里没有 `brief_sha`，brief 校验会被跳过；而 `review_mode` 在 0.1.2 里每轮都会被重写，已经无法回溯。要从干净状态复测，用「放弃旧轮重开」。

### 0.1.3 修掉的事

1. **续跑不再重复掏审稿费**：切完批次就立刻把样本哈希写进 `run_meta.json`，而不是等合并成功才写。以前「切完批次、但审稿或合并中途失败」再跑时，磁盘上没有这个哈希，判定条件为假，会走 `split_batches --archive` 把已出的判词归档、整轮重审——0.1.2 只修到了「切批后一次成功」那条路径。
2. **只在环境变量里填 Key 也能审稿**：预检、出样本、盲审现在共用 `_effective_settings()`（面板值 + 环境变量回退）。以前预检拿的是回退后的 Key、审稿拿的是面板里的空串，这样的人预检能过、审稿必然 401。
3. **补 brief 不再洗白旧判词**：`review_mode` 与 `brief_sha` 只在这一轮第一次开跑时写。事后补 brief 再续跑，旧批次仍记「未判定 persona」，不会被整轮改记成 `briefed`；改了 brief 或换了审稿模型再续跑会被拦下，提示「放弃旧轮重开」。
4. **静态体检的「缺少篇幅约束」不再判反**：写了长度约束的人设不再被判「缺约束」，真没写才提示；证据片段改成在同一段文本里切，人设里有代码块时不再错位。

### 0.1.2 修掉的事

1. **面板真的是中文了**：宿主的词条查法是扁平的 `bundle["panel.title"]`，不展开嵌套 JSON。之前 `i18n/*.json` 写的是嵌套对象，面板上显示的是一屏 `panel.xxx`——现在两份语言包都改成扁平键，缺键时也退回可读文案而不是键名。
2. **最终验收不再必崩**：`merge_reviews.py` 没有 `--final` 参数（那是 `make_scenarios.py` 的），之前多传一个参数导致 argparse 退出码 2，钱花了、封存集用了、还永远拦住重跑。现在只按数据里的 split 判定，烟测也补上了 final 分支。
3. **改过人设后不再卡在续跑**：续跑前比对这轮的人设哈希与模型，不一致就直接说清原因，并给「放弃旧轮重开」（旧目录改名 `rN_stale` 保留，不删）。
4. **续跑不重复计费**：样本哈希没变就不重切批次（`split_batches --archive` 会把已有判词挪进 archive，以前每续跑一次审稿都要重花一遍钱）；`review_concurrency` 现在真的并发，而不是 `for … await` 串行；点「停止」会在下一次请求前退出重试循环。
5. **persona 指标按轮次记模式**：每轮记 `review_mode`，历史里那一轮当时没 brief 就显示「未判定」，闸门也标「persona 项未判定」——事后补 brief 不会让旧成绩看起来是真的。
6. **子进程不再继承 `PERSONA_CMD`**：宿主环境里设过它，上游会悄悄从「调接口」变成「执行命令」；现在显式传 `--backend openai` 并把它摘掉。
7. **审稿接口 200 但内容异常**（空 choices、被过滤）算可重试的接口错误，不再当成配置错误让整轮失败。

### 0.1.1 修掉的三件事

1. **审稿 Key 不再跨厂商回退**：`reviewer_base_url` 与 `base_url` 主机不同时，必须单独填审稿 Key，否则开跑前直接拒绝——不会把 A 家的 Key 当 Bearer 发给 B 家。
2. **长人设不再被截断**：面板编辑框用全量人设初始化（之前用 600 字预览当时初始值，人设超过 600 字一保存就被写短）。
3. **盲审有判据了**：rubric 内联 + 新增 brief 输入；没有 brief 时明确降级为「只判人类感」，面板把 persona 指标标成「未判定」，不再给一个偏乐观的数。

## 目录

```
persona_loop_studio/
├── plugin.toml           # 清单：id / 入口 / UI / 权限
├── __init__.py           # 插件类：动作、流水线、子进程编排、快照
├── config.schema.json    # 设置项与默认值
├── core/
│   ├── lint.py           # 人设静态体检（纯规则，无网络）
│   ├── hints.py          # 26 个标签 → 人设处方
│   └── reviewer.py       # OpenAI 兼容审稿人 + 严格 JSONL 输出
├── ui/panel.tsx          # 托管面板（@neko/plugin-ui）
├── i18n/{zh-CN,en}.json
├── docs/quickstart.md    # 面板里的「第一次调人设」指南
├── tests/test_core.py    # 体检/处方/判词解析/面板契约/i18n 的单元测试
├── tests/test_orchestration.py  # 轮次规划、续跑守卫、子进程环境、设置落盘
└── vendor/persona-loop/  # MIT 副本：scripts / agents / references / assets
```

## 安装

在插件管理里安装 `persona_loop_studio.neko-plugin`（本地安装包），或在源码树里放到 `plugin/plugins/persona_loop_studio/`。

依赖：无第三方 Python 包（persona-loop 的脚本全是标准库），只需要一个兼容 OpenAI 的接口和 Key。

## 权限

`plugin.toml` 里声明了 5 项权限，只在你点按钮跑一轮时才会用到：

- `system.process:spawn` —— 执行随包内置的 persona-loop 脚本（不下载、不执行外部代码）
- `system.fs:write` —— 在插件自己的运行目录写样本、判词、报告和设置
- `system.fs:read` —— 读回自己写的设置、轮次记录、样本与报告（不出插件数据目录）
- `system.env:read` —— 面板里没填 Key 时从环境变量取
- `system.network:connect` —— 只连你填的那个 Base URL

声明是必需的：宿主按这份清单放行，没声明的能力会被拒绝。

## 跑起来要花多少钱

一轮 120 条样本 ≈ 120 次生成 + 3 个批次各一次审稿 + 1 次二次意见。按常见价格是几毛到几块人民币。第一次建议先把 `round_size` 改成 40 验证链路——但注意 40 条必然过不了闸门（默认要 100 条），那只是连通性测试。

## 与上游的关系（署名与许可）

评测流程不是本插件发明的。`vendor/persona-loop/` 是 [persona-loop](https://github.com/Eas00000n/persona-loop) 的**未修改副本**，作者 **Eas0n**（GitHub [@Eas00000n](https://github.com/Eas00000n)，X [@Remake___](https://x.com/Remake___))，MIT 许可。

- 快照提交：`9446167`（2026-12-07 22:03）；21 个文件逐一对过 git blob，与上游完全一致，`.gitattributes` 里 `vendor/** -text` 保证行尾不被本仓库改写。
- 来源、验证命令、未收录的 `docs/`、`examples/`、`tests/`、`SKILL.md`，以及「上游之后又改了什么」，都写在 [`vendor/persona-loop/UPSTREAM.md`](./vendor/persona-loop/UPSTREAM.md)。
- 上游的 `LICENSE` 原样保留在 `vendor/persona-loop/LICENSE`（Copyright (c) 2026 Eas0n），没有被改写或替换。

分工：本插件只做编排与呈现——调脚本、排队、续跑、聚合标签、给处方、渲染面板。评分口径、判定 rubric、判词格式全部来自上游脚本，没有改写、也没有重新授权；上游作者对这部分代码保留著作权，本插件使用这些代码不代表上游为本插件背书。

插件自己的代码同样以 MIT 发布，见根目录 `LICENSE`（其中的 Third-party notice 段说明了 vendored 部分）。要升级 vendors，整目录替换上游某次提交，更新 `UPSTREAM.md` 里的提交号，再跑单测与烟测——不要逐文件手改，否则「未修改」这句话就不成立了。

## 仓库与发版

公开仓库：<https://github.com/1-dcjiang/n.e.k.o_plugin_persona_loop_studio>

开发版安装（二选一）：

1. 放进 N.E.K.O 源码树的 `plugin/plugins/persona_loop_studio/`；
2. 或复制到 `%LOCALAPPDATA%\N.E.K.O\.neko-plugin-installations\plugins\persona_loop_studio\`，重启客户端。

测试：

```bash
python -m unittest discover -s tests -t .   # 90 个单测，不联网（Key 隔离、URL 策略、prompt 契约、面板契约、轮次规划/续跑守卫、续跑计费与 review_mode、判词原子写入、子进程环境、接口格式、vendor 快照/可执行位与 CLI 参数、真人盲测 make/score、i18n 扁平键）
python -m tests.smoke_pipeline               # 整链路烟测，不联网，含最终验收分支
```

发版走官方 CLI。仓库里的 `.github/workflows/verify.yml`、`release.yml` 是
`neko-plugin setup-repo --git --github-actions` 生成的标准模板（头部带 `managed-template`，
不要手改；改了会被 publish 判成非标准工作流）：

```bash
neko-plugin check . --release     # 发版前自检：清单、权限、仓库整洁度
git push                          # 推 tag 之前先让 verify.yml 跑绿
git tag v0.2.1 && git push origin v0.2.1   # release.yml 构建 .neko-plugin 并建 Release
```

Release 由复用工作流 `Project-N-E-K-O/N.E.K.O/.github/workflows/plugin-market-release.yml@main`
构建，带构建产物和 attestation；Market 提审在 <https://market.project-neko.cn/#/upload> 自行完成。

## 已知限制

- **Key 存明文**：写在插件数据目录的 `settings.json` 里（`<数据根>/plugins/persona_loop_studio/data/`）。POSIX 上文件以 0600 创建；Windows 上 `chmod` 基本无效，权限取决于目录 ACL，所以别把数据目录放进共享盘或云同步目录。
- **谁看到了什么**：人设全文会发给你填的**出样本**厂商（它就是她的系统提示词）；brief 和她的回复会发给**审稿**厂商。插件不做别的上传，但你选的那两家会看到这些内容。
- **手动改 `plugin.toml` 的默认值只对没被面板保存过的键生效**：第一次点「保存设置」会把当时全部默认值写进 `settings.json`，此后这些键由面板接管。
- **审稿人不是人**：它的一致性靠二次意见估计，不保证绝对准确。分数绝对值意义有限，趋势和标签分布才是重点。
- **「本轮机械统计」是上游脚本的英文原文**：`lint_samples.py` 的 `flags` 直接显示，没有翻译；改它等于改上游口径。
- **真人盲测要有人来答**：面板能出题、能按答案评分，但答题得把 `rN/human-check/check.html` 发给一个人做完（`serve` 那条「边答边收」没接）。答案只能按最新一轮生成，历史轮次要评分就直接用 `vendor/persona-loop/scripts/human_check.py score`。
- **走 Anthropic 格式时审稿必须另填地址**：审稿只发 OpenAI 兼容的 `/chat/completions`，同一个 Anthropic 地址会 400，预检直接拦下。
- **没有 brief 时 persona 指标不可信**：面板会标成「未判定」，历史里也按轮次标注当时有没有 brief。
- **自定义场景（`--custom / --fresh`）没有面板入口**：要按角色补场景，得直接改上游脚本调用，或在 `scenarios.lock.json` 里加。
- **最终验收没有面板按钮**：`run_round(final=true)` 只从入口调用；封存集只能跑一次，跑完请新建人设版本再继续。中途崩了可以直接再跑，会接着用同一份封存集。
- **小样本量过不了闸门**：`merge_reviews` 默认要求至少 100 条已评样本（`--min-scored 100`），40～80 条只适合验证链路。
- **只有面板和动作文案是中英双语**：静态体检、处方、日志和后端报错仍是中文；`docs/quickstart.md` 也只有中文版。
- **仅中文场景库**：内置语料是 `zh.txt`；要英文场景得自己在 `assets/scenarios/en.txt` 里补。
- **只连 https**：除本机地址外不接受 http。审稿请求不跟随重定向；出样本走上游 `urllib`，仍会跟随重定向，所以出样本地址请只填你自己信任的服务。
- **`useLocalState` 只取首渲染值**：状态晚到时面板会补一次填人设框；但 Key 输入框不会回显已存的值（这是有意为之）。