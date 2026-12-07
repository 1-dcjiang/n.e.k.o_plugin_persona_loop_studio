# 上游来源与许可

这个目录不是本插件的原创代码。它是 [persona-loop](https://github.com/Eas00000n/persona-loop) 的一份**未修改副本**，
作者 Eas0n（GitHub [@Eas00000n](https://github.com/Eas00000n)，X [@Remake___](https://x.com/Remake___))，
以 MIT 许可证发布。请按原作者的作品来对待它。

| 项目 | 值 |
| --- | --- |
| 上游仓库 | <https://github.com/Eas00000n/persona-loop> |
| 快照提交 | `1707689b4a7ae867fc3fe399c8ad96cece42580d`（"Install by telling an agent one sentence"，2026-12-07） |
| 取用时间 | 2026-12-07 |
| 是否修改 | **否**，逐文件与上述提交一致 |
| 许可证 | MIT，原文见 [LICENSE](./LICENSE)（原文保留，未改动） |
| 收录范围 | `agents/`、`assets/`、`references/`、`scripts/`、`README.md`、`LICENSE` |

## 怎么验证「没改过」

`vendor/**` 在 `.gitattributes` 里标成 `-text`，行尾不会被本仓库改写，所以可以直接比对 git blob：

```bash
# 逐个文件的 blob 应与上游 1707689 相同
git clone https://github.com/Eas00000n/persona-loop /tmp/persona-loop
git -C /tmp/persona-loop checkout 1707689
for f in scripts/*.py references/*.md agents/*.md assets/persona-template.md assets/scenarios/*.txt README.md LICENSE; do
  git hash-object "vendor/persona-loop/$f"
  git -C /tmp/persona-loop rev-parse "1707689:$f"
done
```

16 个文件、两列哈希全部相等即为一致（2026-12-07 核对结果：0 处不一致）。

## 没有收录的上游内容

上游还有 `docs/`（流程图、读数说明、画图脚本）和 `examples/ali-catcafe/`（十轮实测的完整数据）。
它们不参与运行，没有复制进来；要看请去上游仓库。

## 上游之后又改了什么

本插件按上面的提交冻结，没有跟着上游滚动。截至 2026-12-07，上游在此之后还有两个提交：

- `0f0acf5` —— `gen_samples.py` 增加 Anthropic 格式后端
- `8cb5a49` —— 统计重复动作，并更新人设模板 / rubric / 文档

要不要升级是独立决定：这些改动会改变出样本与审稿行为，单纯改文档不算升级。升级时请**整目录替换**
（不要逐文件手改），替换后更新本文件的提交号，并重跑 `python -m unittest discover -s tests -t .`
与离线烟测。

## 本插件与上游的分工

本插件只做编排与呈现：调脚本、排队、续跑、聚合标签、给处方、渲染面板。评分口径、判定 rubric、
判词格式全部来自上游脚本，没有改写，也没有重新授权。上游的 MIT 声明不覆盖本插件自己的代码；
本插件自己的许可见仓库根目录的 [LICENSE](../../LICENSE)。