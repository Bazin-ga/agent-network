<p align="center">
  <img src="docs/assets/banner.zh.png" alt="32 个 agent 连成一张网，中间是问题：没有管理者，AI agent 会怎样一起干活？" width="100%">
</p>

<h1 align="center">无领导智能体舰队</h1>

<p align="center">
  没有领导智能体的智能体舰队，没有中心调度者：<br>
  让几个到几十个 Claude Code agent 围着共享记忆各自认领任务、共享发现、直接往主干合代码。
</p>

<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <a href="https://zefancai.com/blog/agent-network/"><img src="https://img.shields.io/badge/博客-阅读全文-2a78d6" alt="博客"></a>
  <a href="https://x.com/LinDingshe59145"><img src="https://img.shields.io/badge/X-@LinDingshe59145-1d1d1b" alt="X"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache_2.0-8b8a85" alt="许可证：Apache 2.0"></a>
</p>

---

## 结果一览

- **16 个 agent、没有管理者，6 小时从零重写 pandoc（文档格式转换工具）**：隐藏测试通过率从单 agent 最高的 30% 提升到 16 个 agent 的 61%（3 轮均值 60.6%，高出 30.2 个百分点）；扩大到 32 个 agent 后达到 69%，且 6 小时结束时仍在上涨。
- **不只是终点领先**：ProgramBench 最难的 5 道从零重写任务里有 4 道，16 个 agent 从第 1 小时到第 6 小时全程领先最好的单 agent。
- **规模翻倍依然划算**：四道题一共 12 次规模翻倍（4 → 8 → 16 → 32）里有 11 次，更大的舰队更快追平小一档 6 小时的分数——中位数快 2.2 倍，追平那一刻的总 token 只有小一档的 0.92 倍。
- **ARC-AGI-3**：32 个 agent 在第 2 小时得 51.8 分；同一套环境里的单 agent 是 9.8 分。

所有 agent 用的都是同一个模型：**DeepSeek V4.1 Flash**。

<p align="center"><img src="docs/assets/pandoc-scaling.zh.png" alt="pandoc 隐藏测试通过率随 6 小时的变化：4、8、16 人（3 轮均值）和 32 人最后分别是 39.9%、45.8%、60.6%、68.9%；5 轮单 agent 在 24% 到 30% 之间" width="88%"></p>

<p align="center"><img src="docs/assets/hour6-four-tasks.zh.png" alt="第 6 小时，16 人对最好的单 agent：pandoc 60.6 对 30.3，gromacs 33.3 对 16.4，php-src 43.7 对 29.1，FFmpeg 21.3 对 12.5" width="80%"></p>

<sub>pandoc 的 4、8、16 人和 FFmpeg 的 4 人各跑 3 轮（展示均值），php-src 的 4 人跑 2 轮，其余规模各跑 1 轮。第五道题 ctags（代码索引工具）是例外，原因见博客。ARC-AGI-3 的结果来自更早的一版协作层，存档在标签 <code>arc-algotune-results</code> 下。哪一轮用的是哪个版本，见 <a href="docs/VERSIONS.md">docs/VERSIONS.md</a>（英文）。</sub>

## 怎么运作

<p align="center"><img src="docs/assets/how-board.zh.png" alt="左：管理者拆任务、分派、汇总。右：agent 从共享记忆里挑事、认领；发现推送给别的 agent；轮流坐的规划席开新事项。" width="88%"></p>

每个 agent 是一个独立的 Claude Code 会话，有自己的 git worktree。agent 在三个时刻调用 `net`：**交付之后、学到东西之后、挑下一件事之前**。每次调用，系统只给它看共享记忆里和它有关的部分。怎么做由 agent 自己决定，系统从不替它拍板。

<p align="center"><img src="docs/assets/how-item.zh.png" alt="一个事项的一生：来自任务、开局规划、规划席或别人的请求；进共享记忆，被派给 agent、认领、交付；主人沉默 20 分钟就放回共享记忆；说做不到的先当假设。发现推送给工作相近的人。" width="88%"></p>

最关键的几条：

- 📋 **共享记忆，一件事一个主人。** 动手前先认领。主人沉默 20 分钟，认领自动失效，交接笔记留给下一个人。
- ✅ **交付算不算数，由任务说了算。** 对一个程序来说，交付要能合进主干、程序还能编译运行才算数。
- 📨 **发现靠推送，不靠自己去翻。** 学到的东西写成一句话，附在工作最相近的 agent 下一次工具调用的结果后面。一条发现被推翻时，更正会送到所有用过它的人。
- ❓ **「做不到」先当假设。** 另一个 agent 拿出证据之前，它不能关掉任何事项。
- 🔄 **看不到分数时，轮流坐规划席。** 每次由一个 agent 暂时放下手上的事，拿参考程序和当前版本对比，把差距开成新事项。
- 👀 **一切公开。** 谁的代码、笔记和完整对话记录，别的 agent 都能读。
- 🧩 **协作层代码里没有任务名。** 任务通过一个小的 HTTP 接口说明自己：有哪些事可做，交付怎样才算数，agent 能不能看到分数。

全部 15 条机制、代码地图和消融开关：**[docs/MECHANISMS.md](docs/MECHANISMS.md)**（英文）。

## 快速开始

需要：Python 3 和 numpy、[CORAL](https://github.com/Human-Agent-Society/CORAL)、[Claude Code](https://docs.claude.com/en/docs/claude-code)，以及一个 Claude Code 能用的模型接口。

```bash
python3 -I netr/netd.py --home RUN --name NAME --count 16 --port PORT --embed none
python3 -I netr/tests/test_netr.py        # 8 个单元测试，用模拟任务
```

本仓库只包含协调层本身。要在你自己的任务上跑，需要写一个任务接口和一个启动器，步骤见 **[docs/USAGE.md](docs/USAGE.md)**（英文）。

## 仓库里有什么

| 路径 | 内容 |
|---|---|
| [`netr/`](netr) | 协调服务 `netd`、agent 用的 `net` 工具和提示词（约 2,500 行 Python） |
| [`openidx.py`](openidx.py)、[`opensbx.py`](opensbx.py) | 统计谁读过、用过哪个共享文件；开局规划时的沙盒隔离 |
| [`docs/`](docs) | [使用说明](docs/USAGE.md) · [机制](docs/MECHANISMS.md) · [版本与局限](docs/VERSIONS.md) |

## 这还是初步的工作

目前我们只用一个模型（DeepSeek V4.1 Flash）试过三类任务（ARC-AGI-3、AlgoTune、ProgramBench），最多 32 个 agent、最长 6 小时，每档人数跑 1 到 3 轮。最明显的弱点是没人发现的回退。

**如果你在更大规模、别的任务或别的模型上跑了，不管结果如何，都欢迎提 issue。**

## 引用

```bibtex
@misc{lin2026network,
  title        = {Decentralized Agent Swarm},
  author       = {Lin, Dingsheng and Cai, Zefan},
  year         = {2026},
  howpublished = {https://zefancai.com/blog/agent-network/}
}
```

## 许可证

Apache License 2.0，见 [LICENSE](LICENSE)。
