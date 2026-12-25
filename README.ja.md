<p align="center">
  <img src="assets/banner.svg" alt="performance-optimizer: 注文APIのフレームグラフ(同縮尺)。変更前116 ms、変更後2.2 ms" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Manojx2005/performance-optimizer/actions/workflows/test.yml"><img src="https://github.com/Manojx2005/performance-optimizer/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="https://agentskills.io"><img src="https://img.shields.io/badge/format-Agent_Skills-ff8c42" alt="Agent Skills format"></a>
  <img src="https://img.shields.io/badge/python-3.8%2B-3776ab?logo=python&logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/dependencies-none-2ea043" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-8b949e" alt="MIT license"></a>
</p>

<h1 align="center">速くする。そして証明する。</h1>

<p align="center"><a href="#インストール">インストール</a> · <a href="#使い方">使い方</a> · <a href="#内容">内容</a> · <a href="#注意">注意</a> · <a href="README.md">English</a></p>

---

AIコーディングエージェントに、ソフトウェアの高速化を「計測 → プロファイル → 最大のボトルネックを修正 → 効果を証明」の手順で行わせるスキルです。Webサイトから組み込みファームウェアまで対応し、必要に応じてマイクロ最適化まで行います。

オープンな [Agent Skills](https://agentskills.io) 形式なので、Claude Code、Codex、Cursor、Gemini CLI、GitHub Copilot、Cline などで同じフォルダをそのまま使えます。

## インストール

```bash
npx skills add Manojx2005/performance-optimizer
```

または `skills/performance-optimizer` フォルダを `~/.claude/skills/`(Claude Code)か `~/.agents/skills/`(その他の多くのエージェント)にコピーしてください。

## 使い方

普段どおりに頼むだけです。「このページが重い」「https://… が遅い原因は?」「APIを高速化して」「この制御ループが1 msに間に合わない」「この関数を徹底的に最適化して」

## 内容

- `SKILL.md`: 作業手順の本体
- `references/`: プロファイリング、Web、バックエンド、データベース、モバイル・デスクトップ・ゲーム、組み込み、インフラ・AIアプリ、言語別、マイクロ最適化、初見のコードベース、コードのない公開URL(WordPress・Shopifyなどのサービス、他社API)
- `scripts/flame.py`: プロファイルをテキスト報告とフレームグラフに変換し、変更前後を比較
- `scripts/bench.py`: 本当に速くなったのか、誤差なのかを統計的に判定。`probe` は公開URLを低負荷で計測(通信の各段階、リダイレクト、圧縮、キャッシュ)

スクリプトは Python 3.8 以上の標準ライブラリだけで動きます。

## 注意

計測結果は [英語版README](README.md#results-so-far) にあります。作者自身が1台のLinux環境で行ったもので、第三者による評価ではありません。組み込みの結果はQEMU上の命令数であり、実機のサイクル数ではありません。モバイル、デスクトップ、ゲーム、ホスティング型サービス(WordPress・Shopifyなど)、他社APIの内容は、実際のプロジェクトではまだ検証していません。

URLだけの場合は調査と提案までです。アクセス権のないサイトの修正や負荷試験は行いません。

## ライセンス

MIT
