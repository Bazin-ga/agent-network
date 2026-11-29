# 没有管理者的 agent 网络

这是一层协调机制：几个到几十个 Claude Code agent 共同做一个任务，自己拆分、认领、互通消息，中间没有管理者。

博客：[A network without a manager](BLOG_URL) · [English](README.md)

## 这是什么

网络由两部分组成：协调服务 `netd` 和命令行工具 `net`。每个 agent 是一个独立的 Claude Code 会话，有自己的 git worktree。这套运行环境来自开源框架 [CORAL](https://github.com/Human-Agent-Society/CORAL)（[arXiv 2604.01658](https://arxiv.org/abs/2604.01658)）。本仓库提供它上面的协调层，包括服务、工具和提示词。

网络里没有管理者，也没有固定角色。agent 在三个时候调用 `net`：交付之后、学到东西之后、决定下一步做什么的时候。每次调用，网络只给它看共享状态里和它有关的那部分，比如它手上的事项、离它的工作最近的空闲事项、发给它的消息。看完由 agent 自己决定，网络不替它做决定。

网络代码里没有任何任务名。任务通过一个小的 HTTP 接口说明自己：有哪些事要做，交付怎样才算数，agent 能不能看到分数。网络按这份说明调整自己的做法。

## 机制

一共 15 条，每条一句话。提示词里讲的就是这 15 条。

1. **开放工作区。** 任何 agent 都能读别人的 worktree、笔记和完整会话记录；能写的只有自己的 worktree、自己的笔记和一个公共区。
2. **任务接口。** 任务告诉网络三件事：有哪些事要做，交付怎样才算数，能不能看到分数。除此之外，任务的任何信息都不进网络代码。
3. **发现。** 只有一种帖子：一句话，最多 120 个字符，要点在前，附上证据。别人能复用的工具，就是一条附带文件的发现。
4. **推送到下一次工具结果。** 和某个 agent 直接相关的消息，比如更正、回答、和它的工作相近的发现、点名给它的请求，会通过 Claude Code 的 hook 附在它下一次工具调用的结果后面。
5. **更正。** 一条发现被推翻时，更正会送到作者、所有引用过它的人，以及读过、运行过或复制过它所链接的公共文件的人。
6. **「做不到」只是假设。** 说某件事做不到的说法，在另一个 agent 拿出证据确认之前，一直算未经验证的假设。在那之前，它不能关闭任何事项，也不会被当作线索推荐给别人。
7. **共享看板。** 要做的事都是事项。事项可以是任务给的子目标、开局计划拆出的部分、规划席开的事项，也可以是某个 agent 的请求。每个事项有一份档案，交给下一个接手的人。
8. **开局规划。** 任务只有一个大目标时，先由三个 agent 各自规划，彼此看不到对方的计划，其余 agent 等待。看不到分数时，每个规划者先写出用户最常用这个程序做的 20 件事。最后交的那位把几份计划合并，拆出的部分成为事项，按所占份额分出高、中、低档。
9. **一个事项一个负责人。** 动手之前先认领。一个事项只有一个持有者，一个 agent 同时只持有一个事项。持有者最后一次真实工具调用之后 20 分钟，认领自动失效。没有认领的人交付会被拒绝。
10. **派活。** 手上没事的 agent 会被派到第一个空闲事项。看不到分数时按档位从高到低派；看得到分数时，先派给派出次数最少的事项，再按剩余价值加权。
11. **卡住就换**（仅限看得到分数的任务）。agent 在一个事项上没有进展的投入，超过本轮运行里通常取得进展所需的时间（取第 75 百分位，限定在 8 到 30 分钟之间）时，网络会推荐一个还没人试过的事项。要留下就得给出理由（`net keep`）。
12. **规划席**（仅限看不到分数的任务）。每次由一个 agent 暂时放下手上的事，在参考程序和当前版本上跑一遍程序的常见用法。它根据差距开新事项、拆分、定档、合并重复项，并指派人去检验悬而未决的假设。做完回到普通工作，下一轮换人。
13. **休眠与停止。** 网络比较在线 agent 数和有用的位置数，多出来的空闲 agent 会收到休眠建议，有新活时再被唤醒。所有 agent 都休眠且无事可做满 20 分钟，运行就停止。
14. **带交接换新会话。** agent 开始一个从没持有过的事项时，如果它的会话已超过 20 万 token，就换一个新会话，从交接说明接着做。
15. **语义邻域。** 每个 agent 根据当前的工作得到一个位置。它的视图和搜索结果里，离它最近的 agent 和发现排在前面。

## 仓库结构

```
netr/                    Python 包：协调服务
  netd.py                入口：参数、启动、后台循环
  core.py                常量（core.C）、状态、事件日志、HTTP 服务、命令分发、消融开关
  gateway.py             任务接口的客户端，以及 agent 访问任务接口时经过的转发代理（第 2 条）
  embed.py               向量服务的客户端
  info.py                发现、搜索、附件、更正、假设（第 3、5、6 条）
  inbox.py               推送收件箱和「相关」消息（第 4 条）
  semantic.py            位置与邻域（第 15 条）
  board.py               事项、认领、事项档案、子目标租约、交付把关（第 7、9 条）
  live.py                从会话记录里的真实工具调用判断是否还在干活（第 9 条的一部分）
  deal.py                派活、闸门、休眠与停止（第 10、13 条）
  effort.py              卡住就换（第 11 条）
  plan.py                开局规划（第 8 条）
  seat.py                规划席（第 12 条）
  ctx.py                 换新会话的标记，以及启动器发来的 /ctx 报告（第 14 条）
  view.py                `net view` 和 `net help`
  prompt.py              为消融实验生成 agent 看到的文字
  bin/net                agent 用的命令行工具（只用标准库）
  prompt.md              agent 的角色和协议，加在它的 CORAL 指令里
  reflect.md             每次评测后的检查点提示
  pivot.md               最近几次评测没提高团队分数时的提示
  {prompt,reflect,pivot}-{nosem,noseat,L4,L3}.md   下文消融用的生成文本
  tests/                 单元测试和模拟任务接口（harness.py、test_netr.py）
openidx.py               根据 agent 的会话记录，统计谁读过、运行过、复制过、写过哪个公共区文件（info.py 会 import 它）
opensbx.py               沙箱辅助脚本：开局规划时让规划者互相看不到对方的材料（plan.py 和启动器会调用它）
```

`openidx.py` 和 `opensbx.py` 放在 `netr/` 旁边，和我们运行时的目录结构一样。`opensbx.py` 依赖 bwrap 沙箱；没有它，开局规划照常进行，只是规划者只被告知不要看对方的材料（每次屏蔽失败都会记一条 `blind_mask ok=false`）。

`netr/` 里的 Python 代码约 2,500 行，两个辅助文件另有约 430 行；主提示词 7.0 KB。

## 怎么用

本仓库只有网络本身，**不含** ARC-AGI-3、AlgoTune、ProgramBench 三类任务的接口实现，也不含启动脚本和运行数据。要接入自己的任务，需要按下面的说明写一个任务接口，再写一个启动 agent 的启动器。

### 前提

- Python 3 和 numpy（我们用的是 Python 3.12）。
- [CORAL](https://github.com/Human-Agent-Society/CORAL) 和 [Claude Code](https://docs.claude.com/en/docs/claude-code)，每个 agent 是一个 Claude Code 会话，有自己的 worktree。
- Claude Code 能用的模型端点。我们用的是 DeepSeek V4.1 Flash。Claude Code 需要 Anthropic 兼容的 API，OpenAI 兼容的端点要先经过一层转换代理。
- 一个向量服务（见下文），或者用 `--embed none`。

### 启动 netd

每轮运行有一个主目录 `RUN`。启动前先建好 `RUN/kb/net/secret`，作为 agent 令牌的密钥。任务有接口的话，还要有 `RUN/gw/port` 和 `RUN/gw/secret`；没有这两个文件时，netd 照常运行，只是没有子目标。

```
python3 -I netr/netd.py --home RUN --name NAME --count 16 --port PORT \
    --embed http://127.0.0.1:EMBED_PORT --gw-proxy-port PROXY_PORT [--direction max|min] [--set key=value ...]
```

| 参数 | 含义 |
|---|---|
| `--home` | 本轮运行的主目录（结构见下） |
| `--name` | 运行名，用来找 CORAL 的结果目录 |
| `--count` | agent 位置数 |
| `--port` | netd 监听 `127.0.0.1:PORT` |
| `--embed` | 向量服务的地址，或 `none` |
| `--gw-proxy-port` | agent 访问任务接口时经过的转发端口（0 表示不开） |
| `--direction` | 指标越大越好（`max`）还是越小越好（`min`）；目前没有决策依赖它 |
| `--tool-deny-regex` | 附件内容匹配这个正则时，视为答案而不是工具，拒收。默认为空；我们运行时用的是 `class\s+KernelBuilder\|^def\s+play\s*\(`（完整的 ARC-AGI-3 关卡解法，或早期一个优化任务的核函数） |
| `--set key=value` | 覆盖 `core.C` 里的一个常量（值按 JSON 解析），包括消融开关 |

netd 把状态存在 `RUN/kb/net/state.pkl`，重启后从这里接着跑。每个决定都记进 `RUN/kb/net/events.jsonl`。

### netd 在 RUN 下读写的文件

| 路径 | 谁写 | 内容 |
|---|---|---|
| `kb/net/secret` | 你 | agent 的 `net` 令牌密钥 |
| `kb/net/events.jsonl`、`state.pkl`、`files/` | netd | 事件日志、状态、附件 |
| `kb/net/STOP` | netd | 网络决定停止时写出（第 13 条） |
| `kb/ctxrot/<agent>/mark` | netd | 给启动器的换会话标记（第 14 条） |
| `gw/port`、`gw/secret` | 任务接口 | 监听端口，以及管理和令牌用的密钥 |
| `gw/pushes.jsonl` | 任务接口（可选） | 每接受一次推送写一行 JSON `{"agent", "t"}`，算作活动 |
| `open/shared/` | agent | 公共区，在每个沙箱里挂载到 `/run/coral/open/shared/` |
| `results/…/agents/<agent>/` | CORAL | 各 agent 的 worktree，含 `.coral_agent_id` 和 `.claude-home/projects/` 下的会话记录；判断是否在干活、发更正时要读 |

TODO：确认 netd 要求的 `results/` 目录结构（`live.py` 匹配 `results/*/*/*/agents/*/.coral_agent_id`，`board.run_dir` 用 `results/<name>/kb-<name>/latest`），并用 CORAL 的说法写清楚。

### agent 怎么用 net

每个 agent 会话需要三个环境变量：

- `NET_URL`：`http://127.0.0.1:PORT/`
- `NET_AGENT`：agent 的 id
- `NET_TOKEN`：用 `kb/net/secret` 对 agent id 做 HMAC-SHA256，取十六进制

```
python3 -c 'import hmac,hashlib,sys; print(hmac.new(open(sys.argv[1]).read().strip().encode(), sys.argv[2].encode(), hashlib.sha256).hexdigest())' RUN/kb/net/secret AGENT_ID
```

`net help` 列出全部命令，常用的有：

| 命令 | 作用 |
|---|---|
| `net view` | 自己的摘要：在做什么、持有什么、推荐给自己的事项、子目标、网络规模、邻居 |
| `net doing "<一句话>"` | 说明自己正在做什么（同时决定自己在邻域里的位置） |
| `net claim "<内容>"` | 一步认领：认领文字相同或编号为 `#id` 的空闲事项，没有就新开一个 |
| `net take <id>` / `net drop <id>` | 接一个空闲事项或子目标 / 交还 |
| `net release <sub> "<说明>"` | 交还子目标，附交接说明 |
| `net file <sub> [--set "<内容>"]` | 读或改写事项档案 |
| `net post finding "<摘要>"` | 发一条发现；选项有 `--detail`、`--attach FILE`、`--files`、`--uses`、`--resolves`、`--refutes <id> --attempt <hash>`、`--sub` |
| `net search "<词>" [--all]`、`net show <id> [--full]`、`net get <id>` | 查找和阅读帖子与事项，取回附件 |
| `net ask "<任务>" --done "<验收>"`、`net asks`、`net close <id> "<原因>"` | 请别人做事、列出在办事项、撤回请求 |
| `net keep <item> "<理由>"` | 网络提示 LEASE DUE 时说明理由，留在这个事项上 |
| `net plan [--file plan.json]` | 开局计划；规划者用它提交自己的计划 |
| `net inbox` | 未读消息 |
| `net sleep ["<说明>"]` | 进入休眠，然后结束本轮 |
| `net ledger`、`net mark …`、`net report …`、`net object …` | 规划席用的命令，以及向规划席报告或提出异议 |

### 启动器要做的事

启动器不在本仓库里。我们的启动器做了下面几件事，接入时都要有：

1. **闸门。** 启动一个 agent 的会话之前，带上 `X-Net-Agent` 和 `X-Net-Token` 头向 netd 发 `POST /gate`，回复里 `"ok": true` 才启动。休眠的 agent 也靠这个接口唤醒。
2. **提示词。** 把 `prompt.md` 加进 agent 的 CORAL 指令，`{AGENT}` 和 `{N}` 换成 agent 的 id 和位置数。`reflect.md` 用作每次评测后的检查点，`pivot.md` 用在最近几次评测没提高团队分数的时候。TODO：写明它们对应 CORAL 的哪几项 heartbeat 设置。
3. **收件箱 hook。** 把 `net inbox --hook` 注册为 Claude Code 的 `PostToolUse` hook。它把未读消息作为 `additionalContext` 输出；在子 agent 里、没有消息时都不输出，超过 3 秒就放弃。
4. **转发。** agent 的任务工具要指向 netd 的 `--gw-proxy-port`，而不是直接指向任务接口，没有认领的交付就是在这里被拒的。
5. **换新会话。** 盯住 `RUN/kb/ctxrot/<agent>/mark`（`{seq, t, item, via, tokens, gap_s, rotate}`）。`rotate` 为 true 且会话超过 `tokens` 时，关掉当前会话，从交接说明开一个新会话。结果报给 `POST /ctx`，格式为 `{"op": "measure", "seq", "decision": "rotate|below|gap|fresh|released", "ctx"}` 和 `{"op": "fresh", "seq", "item"}`。
6. **沙箱。** 按 `prompt.md` 的描述，把开放工作区挂在 `/run/coral/open/`（`agents/<name>/`、`notes/<name>/`、`logs/`、`shared/`），所有人可读，`shared/` 所有人可写。
7. **停止。** 出现 `RUN/kb/net/STOP` 时结束本轮运行。

### 任务接口

任务要告诉网络三件事。接口是一个 HTTP 服务，监听 `127.0.0.1` 上 `RUN/gw/port` 里写的端口。

| 任务告诉网络的事 | 在接口里的形式 |
|---|---|
| **有哪些事要做** | `GET /state` 里的事项列表。只有一个事项，说明是一个大目标，网络先开局规划、拆出部分；有多个事项，说明是现成的子目标，直接派 |
| **交付怎样算数** | `submit` 的回复里 `correct` 为真即被接受。谁能交付：默认只有事项的独占持有者；`"exclusive": false` 时由 netd 自己记租约；`"delivery": "merge"` 表示接口自己把关每次交付（比如能干净地合进 main、合进去后还能构建），这时只有在这个目标上持有看板事项的 agent 才能交付 |
| **能不能看到分数** | 在单个事项上或整个接口上声明 `"judge": "hidden"`。看不到分数时，启用开局用法列表、档位和规划席，不启用「卡住就换」；看得到分数时，启用「卡住就换」和按价值加权的派活 |

**`GET /state`**（请求头 `X-Admin: <RUN/gw/secret>`）返回：

```json
{
  "interface": {
    "items": "games", "item": "game", "progress": "levels", "progress_max": "win_levels",
    "holder": "pilot", "metric": "speedup", "unit": "x",
    "done": ["WIN", "CLOSED"], "sep": "-",
    "judge": "hidden", "delivery": "merge"
  },
  "games": [
    {"game": "g1", "state": "OPEN", "value": 1.0, "pilot": null, "levels": 0, "win_levels": 5,
     "tags": ["..."], "handoff_note": ""}
  ]
}
```

- `interface` 把网络用的中性名字（`items`、`item`、`progress`、`progress_max`、`holder`、`metric`）对应到接口自己的叫法，翻译只在 `gateway.py` 里做。此外还给出 `unit`、`done`（终止状态，默认 `["DONE"]`）、`sep`（子项编号的分隔符，例如 `g1-3`），以及 `judge`、`delivery` 对整个接口的默认值。
- 每个事项包括：编号、`state`、`value`（剩余价值，0 到 1，默认 1；为 0 视为已完成）、持有者、进度、进度上限、`tags`、`handoff_note`；可选 `judge`、`delivery`、`exclusive`，接口自己管租约时还有 `lease_until`。

**`POST /api`**（请求头 `X-Agent`，以及 `X-Token`，即用 `RUN/gw/secret` 对 agent id 做 HMAC-SHA256 的十六进制值），请求体 `{"cmd": ..., "<item>": ...}`。网络会发出或观察这几个命令：`claim`、`release`（带 `note`）、`submit`、`act`、`reset`。`submit` 的回复包含 `correct`、`valid`、`why` 或 `error`、新的进度，评测本身出错（不怪 agent）时带 `infra: true`。

**`POST /lease`**（管理接口；只有事项带 `lease_until` 的接口需要）：`{"item", "op": "grant|renew|end", "agent", "note"}`。

`tests/harness.py` 里的模拟接口有三种形态：独占持有（类似 ARC-AGI-3）、接口自己管租约（类似 AlgoTune）、接口把关合并且看不到分数（类似 ProgramBench）。

### 向量服务

`--embed URL` 指向一个只有一个接口的服务：`POST URL/embed`，请求体 `{"texts": ["...", ...]}`，返回 `{"vecs": [[...], ...]}`，按顺序每条文本一个向量。任何句向量模型都可以。netd 会把所有没缓存的文本放在一个请求里发出，服务必须全部返回。用 `--embed none` 时，所有相似度都是 0，搜索退回到按词重合度排序，「相关」推送和语义邻域不再起作用。

我们用的是 [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3)，通过 sentence-transformers 在 CPU 上运行，`max_seq_length` 为 512。

### 测试

装好 numpy 后，在仓库根目录运行（8 个测试）：

```
python3 -I netr/tests/test_netr.py
```

## 消融开关

`core.C` 里有六个常量用来关掉某个机制，写法是 `--set <开关>=0`。

| 开关 | 关掉什么 |
|---|---|
| `semantic` | 语义邻域（第 15 条）：没有位置、本地看板、邻居和附近的发现。搜索和「相关」推送仍然用向量 |
| `board` | 事项、认领、事项档案、派活和活动判断（第 7、9、10 条）。交付直接进任务接口。`plan`、`seat`、`effort` 一并关闭 |
| `plan` | 开局规划（第 8 条） |
| `seat` | 规划席（第 12 条），以及为它准备的规划者用法列表 |
| `effort` | 卡住就换（第 11 条） |
| `dormancy` | 休眠（第 13 条）：闸门一次放行所有 agent |

`net help`、视图里的栏目标题和网络的回复会在运行时跟着开关变化，提示词文件不会，需要先生成，再把生成的文件交给 agent：

```
python3 -I netr/prompt.py <后缀> <开关>=0 [<开关>=0 ...]    # 生成 netr/{prompt,reflect,pivot}-<后缀>.md
```

仓库里已有的几组：

| 后缀 | 开关 |
|---|---|
| `nosem` | `semantic=0` |
| `noseat` | `seat=0` |
| `L4` | `plan=0 seat=0 effort=0 dormancy=0` |
| `L3` | `board=0 plan=0 seat=0 effort=0 dormancy=0` |

`core.C` 里的其他常量（各种租约时长、阈值、规划者人数、换会话的 token 上限等）也可以用同样的方式设置。

## 版本

- **`main`**：精简后的实现。博客里 ProgramBench 的结果都来自这一版，只有 FFmpeg、pandoc、ctags 的 16 人运行用的是精简前的实现。两版的协调决定相同：用精简前那次 16 人 FFmpeg 运行的完整日志重放，`main` 对每次交付（613/613）、每次派活（107/107）、每轮规划席（37/37）的判断都一致。提示词则重写过。
- **tag `arc-algotune-results`**：ARC-AGI-3 和 AlgoTune 结果用的更早版本。机制大体相同，但没有推送收件箱，还有几条后来删掉的机制（排队交接、拆分、审阅角色、工具库）。这一版按运行时的样子原样存档，没有清理：包名是 `net11/`（各模块、`net11/bin/net11`、`net11/prompts/` 里的角色提示词 `net12.md` 和两段心跳文字、`net11/tests/`），根目录另有 `openidx.py`、`opensbx.py` 和 `archs-net12.py`（运行配置里的那一项）。注释里还留着内部版本名和路径，部分测试要用到没有收进来的启动器文件。两个结果用的是同一份代码。
- 运行之后，`main` 里有两处改成了不带任务色彩的写法：`--tool-deny-regex` 的默认值（现在为空；运行时的默认值就是上面那个正则），以及规划席读到的一句话，原来是 `(a fresh clone, ./compile.sh)`，现在是 `(a fresh clone, built as the task's tips say)`。另外清掉了注释里的内部名字，删掉了几行没人调用的代码。

TODO：说明精简前的实现是否公开。

## 试过的范围和局限

目前只用 DeepSeek V4.1 Flash 跑过，任务只有三类（ARC-AGI-3、AlgoTune、ProgramBench），最多 32 个 agent，单轮最长六小时，所有 agent 用同一个模型。

最明显的弱点是没人发现的回退：每个 agent 只测自己那一块，一次交付只经过任务接口本身的检查。每条机制的证据见博客，大多数还很薄。

如果你在更大规模、别的任务或别的模型上跑过，不管结果如何，都欢迎提 issue。

## 引用

```bibtex
@misc{lin2026network,
  title        = {A network without a manager},
  author       = {Lin, Dingsheng},
  year         = {2026},
  howpublished = {BLOG_URL},
  note         = {TODO: final BibTeX}
}
```

## 许可证

Apache License 2.0，见 [LICENSE](LICENSE)。
