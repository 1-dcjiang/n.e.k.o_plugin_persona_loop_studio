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

- **静态体检**：19 条确定性规则，专挑「必然出戏」的写法（助手词、绝对化、没有台词样例、人设自身用 markdown 导致回复带列表……）。
- **盲审**：审稿模型只拿到 `batch-NN.md`（对方说什么 + 她回什么）和一份 **brief**（她应该是谁）；拿不到人设原文、拿不到上一轮分数。判据是上游 `references/review-rubric.md` 全文内联进系统提示，不要求模型去「读文件」。
- **病根与处方**：26 个标签每个都对应「表现 / 该动人设哪一句 / 常见根因」，不是给个分数就完事。
- **防刷分**：场景有 lock 文件，用过的不会再抽；改完人设换新场景复测。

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
├── tests/test_core.py    # 体检/处方/判词解析 的单元测试
└── vendor/persona-loop/  # MIT 副本：scripts / agents / references / assets
```

## 安装

在插件管理里安装 `persona_loop_studio.neko-plugin`（本地安装包），或在源码树里放到 `plugin/plugins/persona_loop_studio/`。

依赖：无第三方 Python 包（persona-loop 的脚本全是标准库），只需要一个兼容 OpenAI 的接口和 Key。

## 权限

`plugin.toml` 里声明了 4 项权限，只在你点按钮跑一轮时才会用到：

- `system.process:spawn` —— 执行随包内置的 persona-loop 脚本（不下载、不执行外部代码）
- `system.fs:write` —— 在插件自己的运行目录写样本、判词、报告和设置
- `system.env:read` —— 面板里没填 Key 时从环境变量取
- `system.network:connect` —— 只连你填的那个 Base URL

声明是必需的：宿主按这份清单放行，没声明的能力会被拒绝。

## 跑起来要花多少钱

一轮 120 条样本 ≈ 120 次生成 + 3 个批次各一次审稿 + 1 次二次意见。按常见价格是几毛到几块人民币。第一次建议把 `round_size` 改成 40 先验证链路。

## 与上游的关系

`vendor/persona-loop/` 是 [Eas00000n/persona-loop](https://github.com/Eas00000n/persona-loop) 的 MIT 副本（scripts / agents / references / assets），只读不改。本插件负责编排、进度、结果解读；评分口径、闸门阈值、判词格式全部沿用上游脚本，不重新实现——这样上游更新时替换 vendor 目录即可。

插件自身的代码同样以 MIT 发布；`vendor/persona-loop/LICENSE` 保留原许可与署名。

## 仓库与发版

公开仓库：<https://github.com/1-dcjiang/n.e.k.o_plugin_persona_loop_studio>

开发版安装（二选一）：

1. 放进 N.E.K.O 源码树的 `plugin/plugins/persona_loop_studio/`；
2. 或复制到 `%LOCALAPPDATA%\N.E.K.O\.neko-plugin-installations\plugins\persona_loop_studio\`，重启客户端。

测试：

```bash
python -m unittest discover -s tests -t .   # 25 个单测，不联网（含审稿 Key 隔离、URL 策略、prompt 契约）
python -m tests.smoke_pipeline               # 整链路烟测，不联网，会打印 scores.json 关键字段
```

发版走官方 CLI。仓库里的 `.github/workflows/verify.yml`、`release.yml` 是
`neko-plugin setup-repo --git --github-actions` 生成的标准模板（头部带 `managed-template`，
不要手改；改了会被 publish 判成非标准工作流）：

```bash
neko-plugin check . --release     # 发版前自检：清单、权限、仓库整洁度
git push                          # 推 tag 之前先让 verify.yml 跑绿
git tag v0.1.1 && git push origin v0.1.1   # release.yml 构建 .neko-plugin 并建 Release
```

Release 由复用工作流 `Project-N-E-K-O/N.E.K.O/.github/workflows/plugin-market-release.yml@main`
构建，带构建产物和 attestation；Market 提审在 <https://market.project-neko.cn/#/upload> 自行完成。

## 已知限制

- **Key 存明文**：写在插件数据目录的 `settings.json` 里（`<数据根>/plugins/persona_loop_studio/data/`），文件权限已收紧到 600（仅当前用户可读）。仍是明文，别把它拷进共享目录或云盘。
- **手动改 `plugin.toml` 的默认值只对没被面板保存过的键生效**：面板点过「保存设置」之后，`settings.json` 会接管这些字段。
- **审稿人不是人**：它的一致性靠二次意见估计，不保证绝对准确。分数绝对值意义有限，趋势和标签分布才是重点。
- **没有 brief 时 persona 指标不可信**：面板会标成「未判定」，别拿它下结论。
- **自定义场景（`--custom / --fresh`）没有面板入口**：要按角色补场景，得直接改上游脚本调用，或在 `scenarios.lock.json` 里加。
- **最终验收**：`--final` 会用封存集，只能跑一次（插件会拦住第二次），跑完请新建人设版本再继续。
- **仅中文场景库**：内置语料是 `zh.txt`；要英文场景得自己在 `assets/scenarios/en.txt` 里补。
- **只连 https**：除本机地址外不接受 http，也不跟随重定向（避免 Key 跟着跳转泄漏）。