# 律ゴシック UI / Ritsu Sans UI JP

日本語UI向けのオープンライセンス合成フォント。源ノ角ゴシック JP の漢字と英数字、ヒカリ角ゴ J Condensed の仮名、焼いた送り、比例の半角数字を、一つの静的ファミリーにまとめる。

このリポジトリは律ゴシック UI の制作専用。公開版ではない。生成設定は `configs/recipe.toml`、出力は `dist/` です。漢字と英数字は源ノ角ゴシック JP 2.005、拡張漢字は源ノ角ゴシック 2.005 の日本語版。仮名199字はヒカリ角ゴ J Condensed v0.93 の輪郭に、その palt の位置と送りを一度焼く。和文約物は源ノ角ゴシックの輪郭に、その palt を一度焼く。全角数字は輪郭を保って 0.85 em、全角空白も 0.85 em、全角英字は 1 em。半角英数字は比例のまま。地域別 locl は同じ日本語版から写し、言語を指定しないときは日本語。足りない記号は 6.3 万グリフまで足す。絵文字、tnum、pnum、斜線付き 0 は入れない。ウェイトは 100、300、350、400、500、700、900。350 と 400 の仮名は Book、900 の仮名は ExtraBold。実機、行高、公開条件は未了。

- [製品仕様](docs/font-spec.md)：何を完成させるか
- [生成・検証仕様](docs/build-spec.md)：制作手順と品質保証
- [作業規約](AGENTS.md)：開発原則と承認境界

フォントのライセンスは SIL OFL 1.1。生成ツール、テスト、このリポジトリで書いた設定と文書のライセンスは MIT（`LICENSE`）。`data/web-slices.txt` は Apache-2.0。

## 試作の生成

開発環境は WSL2/Linux、Python 3.14、uv。初回だけ依存を入れる。

```bash
uv sync
uv run ritsu-ui-jp fetch
uv run ritsu-ui-jp build --weights all
uv run ritsu-ui-jp validate
uv run ritsu-ui-jp audit
uv run ritsu-ui-jp package
```

`fetch` は `configs/sources.lock.toml` のハッシュを確認し、無いファイルだけ取得する。`build` は `configs/recipe.toml` を読み、`dist/` に TTF を、`dist/web/` に unicode-range で割った WOFF2 と CSS を書く。`validate` の結果は `build/validation.json`。`audit` はその記録を `audit/index.html` に写し、送り、数字、結合、地域、カーニング、縦書き、ウェイト、行間の組版を検査の下に置く。`package` は内部検査後に、対象の TTF・Web ファイル、配布用 README、ライセンス、`SHA256SUMS` をまとめた `build/RitsuSansUIJP-candidate.zip` を作る。外部検査は [生成・検証仕様](docs/build-spec.md) を参照する。

送りや素材パスは `configs/recipe.toml` で変える。処理の種類を未知の値にすると、ビルドは止める。

2 回ビルドしてハッシュが一致するか見る。

```bash
uv run ritsu-ui-jp repro
```

現行試作のクリーンビルドと検査結果は [2026-12-06 の検証記録](configs/verification-2026-12-06.md) にある。旧試作の結果は [2026-12-02 の記録](configs/repro-2026-12-02.md) を参照。

生成したフォントは OS へインストールしない。Windows、Android、iOS ではまだ確認していない。
