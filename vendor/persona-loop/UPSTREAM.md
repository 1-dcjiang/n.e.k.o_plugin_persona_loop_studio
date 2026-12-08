# 上游来源与许可

这个目录不是本插件的原创代码。它是 [persona-loop](https://github.com/Eas00000n/persona-loop) 的一份**未修改副本**，
作者 Eas0n（GitHub [@Eas00000n](https://github.com/Eas00000n)，X [@Remake___](https://x.com/Remake___))，
以 MIT 许可证发布。请按原作者的作品来对待它。

| 项目 | 值 |
| --- | --- |
| 上游仓库 | <https://github.com/Eas00000n/persona-loop> |
| 快照提交 | `94461673e736f0ab9451582ff445b11cd08fe175`（"Put the replies in front of a person"，2026-12-07 22:03 +0800） |
| 取用时间 | 2026-12-08 |
| 是否修改 | **否**，逐文件与上述提交一致 |
| 许可证 | MIT，原文见 [LICENSE](./LICENSE)（原文保留，未改动） |
| 收录范围 | `agents/`、`assets/`、`references/`、`scripts/`、`README.md`、`README.en.md`、`INSTALL.md`、`LICENSE` |

相对上一份快照 `1707689`，这次同步了上游三个提交：`0f0acf5`（`gen_samples.py` 支持 Anthropic 格式后端）、
`8cb5a49`（统计重复动作，更新人设模板 / rubric / 文档）、`9446167`（真人盲测 `scripts/human_check.py`）。

## 怎么验证「没改过」

`vendor/**` 在 `.gitattributes` 里标成 `-text`，行尾不会被本仓库改写，所以可以直接比对 git blob：

```bash
# 逐个文件的 blob 应与上游 9446167 相同
git clone https://github.com/Eas00000n/persona-loop /tmp/persona-loop
git -C /tmp/persona-loop checkout 9446167
for f in scripts/*.py references/*.md agents/*.md assets/persona-template.md \
         assets/human-check.html assets/scenarios/*.txt README.md README.en.md INSTALL.md LICENSE; do
  git hash-object "vendor/persona-loop/$f"
  git -C /tmp/persona-loop rev-parse "9446167:$f"
done
```

21 个文件、两列哈希全部相等即为一致（2026-12-08 核对结果：0 处不一致）。
Windows 上 `git hash-object` 会受 `core.autocrlf` 影响，想比原始字节就加 `--no-filters`：
`git hash-object --no-filters vendor/persona-loop/scripts/gen_samples.py`。

## 文件模式

上游把 `gen_samples.py`、`lint_samples.py`、`make_scenarios.py`、`merge_reviews.py`、`split_batches.py`
记成 `100755`，`human_check.py` 是 `100644`。本仓库一开始在 Windows 上复制，模式位全落成了 `100644`；
0.2.1 把这五个补回 `100755`（只改 index 里的模式，blob 不变）。核对：

```bash
git ls-files -s vendor/persona-loop/scripts        # 上面五个 100755，human_check.py 100644
git -C /tmp/persona-loop ls-tree -r 9446167 -- scripts
```

Windows 的 `core.filemode=false` 会让普通 `chmod` 进不了 git，改模式得走
`git update-index --chmod=+x <path>`。`tests/test_core.py` 里有一条测试盯住这六个模式。

## 没有收录的上游内容

上游还有 `docs/`（流程图、读数说明、画图脚本）、`examples/`（`ali-catcafe/` 与 `formula-test/` 两套实测数据）、
`tests/`（上游自己的脚本测试）和 `SKILL.md`（面向另一套 agent 的入口说明）。
它们不参与本插件运行，没有复制进来；要看请去上游仓库。

## 上游之后又改了什么

本插件按上面的提交冻结，没有跟着上游滚动。截至 2026-12-08 核对，上游没有比 `9446167` 更新的提交
（`git log 9446167..origin/HEAD` 为空）。

要不要升级是独立决定：这些改动会改变出样本与审稿行为，单纯改文档不算升级。升级时请**整目录替换**
（不要逐文件手改），替换后更新本文件的提交号，并重跑 `python -m unittest discover -s tests -t .`
与离线烟测。

## 本插件与上游的分工

本插件只做编排与呈现：调脚本、排队、续跑、聚合标签、给处方、渲染面板。评分口径、判定 rubric、
判词格式全部来自上游脚本，没有改写，也没有重新授权。上游的 MIT 声明不覆盖本插件自己的代码；
本插件自己的许可见仓库根目录的 [LICENSE](../../LICENSE)。