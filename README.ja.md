<p align="center">
  <img src="docs/assets/banner.ja.png" alt="ネットワークでつながった 32 体のエージェントと、中央の問い：マネージャーなしで AI エージェントが働くとどうなるか" width="100%">
</p>

<h1 align="center">Decentralized Agent Swarm</h1>

<p align="center">
  リーダーのいない分散型エージェント群を動かす調整レイヤー。<br>
  数体から数十体の Claude Code エージェントが一つのタスクを分担し、共有メモリ上で作業を引き受け、発見を共有し、直接 main に統合します。
</p>

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh.md">简体中文</a> · <b>日本語</b>
</p>

<p align="center">
  <a href="https://zefancai.com/en/blog/agent-network/"><img src="https://img.shields.io/badge/blog-記事を読む-2a78d6" alt="ブログ"></a>
  <a href="https://x.com/LinDingshe59145"><img src="https://img.shields.io/badge/X-@LinDingshe59145-1d1d1b" alt="X"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache_2.0-8b8a85" alt="ライセンス：Apache 2.0"></a>
</p>

---

## 結果の概要

- **16 体のエージェントが、マネージャーなしで pandoc を 6 時間でゼロから書き直しました。** 隠しテストの 61%（3 回平均 60.6%）に合格し、最良の単体エージェント（30.3%）を 30 ポイント上回りました。32 体では 69% に達し、時間切れの時点でもまだ伸びていました。
- **最後だけでなく、ずっと先行：** ProgramBench で最も難しい 5 題のうち 4 題で、16 体のエージェントは 1 時間目から 6 時間目まですべての時点で最良の単体エージェントを上回りました。
- **人数を倍にしても割に合う：** 4 題で計 12 回の倍増（4 → 8 → 16 → 32）のうち 11 回で、大きいチームは一つ小さいチームの 6 時間スコアにより速く到達しました（中央値で 2.2 倍速く、到達時点のトークン消費は 0.92 倍）。
- **ARC-AGI-3：** 32 体で 2 時間時点 51.8 点。同じ環境の単体エージェントは 9.8 点です。

すべてのエージェントが同じモデル **DeepSeek V4.1 Flash** を使っています。

<p align="center"><img src="docs/assets/pandoc-scaling.ja.png" alt="pandoc の隠しテスト合格率の 6 時間の推移：4・8・16 体（3 回平均）と 32 体はそれぞれ 39.9%、45.8%、60.6%、68.9% で終了。単体エージェント 5 回は 24〜30%" width="88%"></p>

<p align="center"><img src="docs/assets/hour6-four-tasks.ja.png" alt="6 時間後、16 体と最良の単体エージェントの比較：pandoc 60.6 対 30.3、gromacs 33.3 対 16.4、php-src 43.7 対 29.1、FFmpeg 21.3 対 12.5" width="80%"></p>

<sub>pandoc の 4・8・16 体と FFmpeg の 4 体は各 3 回（平均を表示）、php-src の 4 体は 2 回、その他は各 1 回の実行です。5 題目の ctags は例外で、その理由はブログで説明しています。ARC-AGI-3 の結果はネットワークの以前のバージョンによるもので、タグ <code>arc-algotune-results</code> に保存しています。どの実行がどのバージョンかは <a href="docs/VERSIONS.md">docs/VERSIONS.md</a>（英語）を参照してください。</sub>

## 仕組み

<p align="center"><img src="docs/assets/how-board.ja.png" alt="左：マネージャーが分割・割り当て・統合する。右：エージェントは共有メモリから作業を選んで引き受け、発見は他のエージェントに届けられ、交代制のプランナー席が新しい項目を立てる。" width="88%"></p>

各エージェントは独立した Claude Code セッションで、自分専用の git worktree を持ちます。エージェントは **何かを納品した後、何かを学んだ後、次に何をするか選ぶとき** の 3 回、`net` を呼び出します。呼び出しのたびに、共有メモリのうちそのエージェントに関係する部分だけが示されます。決めるのはエージェント自身で、調整レイヤーが代わりに決めることはありません。

<p align="center"><img src="docs/assets/how-item.ja.png" alt="項目のライフサイクル：タスク、最初の計画、プランナー席、他者の依頼から生まれ、共有メモリに載り、配られ、引き受けられ、納品される。担当者が 20 分沈黙すると共有メモリに戻る。「できない」は仮説として残る。発見は近い作業をしているエージェントに届く。" width="88%"></p>

特に重要な考え方：

- 📋 **共有メモリは一つ、項目ごとに担当者は一人。** 作業の前にまず引き受けます。担当者が 20 分沈黙すると引き受けは自動的に失効し、引き継ぎメモは項目に残ります。
- ✅ **納品が有効かどうかはタスクが決める。** プログラムなら、main にマージでき、ビルドと実行が通るときだけ有効です。
- 📨 **発見は取りに行くのではなく、届けられる。** 学んだことは 1 行にまとめられ、作業内容が最も近いエージェントの次のツール結果に添えられます。発見が覆されると、それを使った全員に訂正が届きます。
- ❓ **「できない」は仮説として扱う。** 別のエージェントが証拠で確認するまで、それで項目が閉じられることはありません。
- 🔄 **スコアが見えないときは交代制のプランナー席。** 一度に一体だけが手元の作業を離れ、参照プログラムと現在のビルドを比べ、差分を新しい項目にします。
- 👀 **すべて公開。** どのエージェントも、他のエージェントのコード、メモ、会話記録の全文を読めます。
- 🧩 **調整レイヤーのコードにタスク名はない。** タスクは小さな HTTP インターフェースで自分を説明します：何をすべきか、いつ納品が有効か、エージェントにスコアが見えるか。

15 の仕組みすべて、コードの構成、アブレーション用スイッチ：**[docs/MECHANISMS.md](docs/MECHANISMS.md)**（英語）。

## クイックスタート

必要なもの：Python 3 と numpy、[CORAL](https://github.com/Human-Agent-Society/CORAL)、[Claude Code](https://docs.claude.com/en/docs/claude-code)、Claude Code から使えるモデルのエンドポイント。

```bash
python3 -I netr/netd.py --home RUN --name NAME --count 16 --port PORT --embed none
python3 -I netr/tests/test_netr.py        # モックタスクを使う 8 つの単体テスト
```

このリポジトリに含まれるのは調整レイヤー本体だけです。自分のタスクで動かすには、タスク用のインターフェースとランチャーを書く必要があります。手順は **[docs/USAGE.md](docs/USAGE.md)**（英語）を参照してください。

## リポジトリの中身

| パス | 内容 |
|---|---|
| [`netr/`](netr) | 調整サービス `netd`、エージェントが使う `net` ツール、プロンプト（Python 約 2,500 行） |
| [`openidx.py`](openidx.py)、[`opensbx.py`](opensbx.py) | どの共有ファイルを誰が読み、使ったかの記録と、最初の計画のためのサンドボックス |
| [`docs/`](docs) | [使い方](docs/USAGE.md) · [仕組み](docs/MECHANISMS.md) · [バージョンと限界](docs/VERSIONS.md) |

## まだ初期段階の研究です

これまでに試したのは一つのモデル（DeepSeek V4.1 Flash）と 3 種類のタスク（ARC-AGI-3、AlgoTune、ProgramBench）だけで、最大 32 体、最長 6 時間、各人数につき 1〜3 回の実行です。最大の弱点は、誰も気づかない退行です。

**より大きな規模、別のタスク、別のモデルで試した方は、結果がどうであれ issue を立てていただけるとうれしいです。**

## 引用

```bibtex
@misc{lin2026network,
  title        = {Decentralized Agent Swarm},
  author       = {Lin, Dingsheng and Cai, Zefan},
  year         = {2026},
  howpublished = {https://zefancai.com/en/blog/agent-network/}
}
```

## ライセンス

Apache License 2.0。[LICENSE](LICENSE) を参照してください。
