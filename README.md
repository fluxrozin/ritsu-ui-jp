# 律ゴシック UI / Ritsu Sans UI JP

メニュー、フォーム、表で使う日本語の字送りを詰め、仮名・漢字・英数字を一つのファミリーにまとめた UI 向け書体です。ヒカリ角ゴ J Condensed の仮名と源ノ角ゴシック JP の和文約物に `palt` の位置と送りを焼き込み、半角英数字は比例幅を維持します。

**現行は意匠承認済みの試作です。** 静的 TTF と、文字を保持した分割 WOFF2 を7ウェイト生成します。正式公開に向けて、Windows 11 の一部環境でのウェイト選択と、Chromium での切片をまたぐ組版に課題が残っています。[Windows 実機の記録](docs/evidence/windows-2026-12-06/readme.md)

![律ゴシック UI Regular と源ノ角ゴシック JP Regular の12・14・16pxの比較](docs/assets/regular-comparison.png)

![100、300、350、400、500、700、900の7ウェイトを14pxで比較](docs/assets/weights.png)

## 生成と検証

仮名の置換に合わせてカーニングを組み直し、地域別字形 `locl`、結合記号配置 `mkmk`、日本語異体字シーケンスを扱います。自動検査は、収録文字や送りに加え、HarfBuzz による置換と組版を検証します。

12月6日の試作は内部検査 **214件合格・未実施3件**、OTS **1,449フォント合格**。クリーンビルド2回と配布用データの **1,451ファイル**が一致しました。FontBakery の警告と再検査の扱いも [検証記録](configs/verification-2026-12-06.md) にあります。個別結果とハッシュは [検証データ](docs/evidence/2026-12-06/readme.md) で確認できます。

- [製品仕様](docs/font-spec.md)
- [生成・検証仕様](docs/build-spec.md)
- [作業規約](AGENTS.md)

フォントのライセンスは SIL OFL 1.1。生成ツール、テスト、このリポジトリで書いた設定と文書のライセンスは MIT（`LICENSE`）。`data/web-slices.txt` は Apache-2.0。

## 試作の生成

開発環境は WSL2/Linux、Python 3.14、uv。初回だけ依存を入れる。

```bash
uv sync --locked
uv run ritsu-ui-jp fetch
uv run pytest
uv run ritsu-ui-jp build --weights all
uv run ritsu-ui-jp validate
uv run ritsu-ui-jp audit
uv run ritsu-ui-jp package --out build/local/RitsuSansUIJP-candidate.zip
```

`fetch` は `configs/sources.lock.toml` の SHA-256 で素材を照合します。`build` は `configs/recipe.toml` を読み、`dist/` に TTF と生成記録、`dist/web/` に WOFF2 と CSS を書きます。`validate` の結果は `build/validation.json`、組版を確認する監査ページは `audit/index.html` に生成されます。`package` は内部検査後に試作 ZIP を書きます。

再現性を確認するには、独立したディレクトリでビルドした2回分を照合します。

```bash
uv run ritsu-ui-jp repro
```

GitHub Actions は push と pull request で素材取得と pytest を実行します。手動実行では Regular の確認、全7面と外部検査、全ファイルの再現性検査を選べます。

生成したフォントは OS にインストールせずに確認します。
