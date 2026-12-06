# Ritsu Sans UI JP / 律ゴシック UI

Ritsu Sans UI JP is a proportional sans-serif for Japanese user interfaces. Kana and Japanese punctuation ship with condensed spacing already applied, so menus, forms, tables, notifications, and filenames stay compact at UI sizes. Kanji, kana, and Latin belong to one family. Halfwidth letters and digits keep their proportional widths.

**The current build is a design-approved prototype, not a release.** It produces seven static weights as TTF, and WOFF2 slices that keep every character. Weight selection on some Windows 11 setups, and line breaking that crosses slices in Chromium, are still open. [Windows notes](docs/evidence/windows-2026-12-06/readme.md)

![Ritsu Sans UI JP Regular beside Source Han Sans JP Regular at 12, 14, and 16px](docs/assets/regular-comparison.png)

![Thin 100, Light 300, DemiLight 350, Regular 400, Medium 500, Bold 700, and Black 900 at 14px](docs/assets/weights.png)

## Use

Desktop, phone, and web UI: menus, forms, tables, notifications, dates and times, filenames, and short running text. The face favors accurate Japanese shapes, small-size readability, dense kana, and Latin that sits beside Japanese.

## Features

- **UI density is the default.** The 199 kana come from Hikari Gothic J Condensed, with that face’s proportional positions and advances baked in once. Japanese punctuation from Source Han Sans JP is condensed the same way. Fullwidth digits and the ideographic space are 0.85 em, and the ten fullwidth digits share one width. Halfwidth Latin and digits stay proportional. Applications do not enable `palt`; the feature that would restore the wider advances is removed.
- **One family, from real masters.** Kanji, the Japanese default shapes, and halfwidth Latin come from Source Han Sans JP. The seven weights are Thin 100, Light 300, DemiLight 350, Regular 400, Medium 500, Bold 700, and Black 900. A weight is built only when a real master exists. There is no variable font and no synthesized bold.
- **Japanese text stays Japanese.** Required kanji and non-kanji, Source Han Sans JP variation sequences, and vertical alternates are kept. Regional `locl` forms apply when a language is requested; otherwise the text stays Japanese. Combining-mark positioning (`mkmk`) is included. Kana kerning is rebuilt from Hikari Gothic. Emoji use the operating system’s fallback.
- **Web slices keep every character.** A passing TTF is split into WOFF2 by `unicode-range`, without dropping characters. Slices do not overlap, and together they match the TTF cmap and advances. The stylesheet selects the slices the page needs.
- **Line boxes stay put.** Horizontal line metrics follow Source Han Sans JP, including across weights. Vertical writing keeps Source Han Sans alternates and vertical advances.

## Build and check

The development environment is WSL2/Linux, Python 3.14, and uv. Install dependencies once:

```bash
uv sync --locked
uv run ritsu-ui-jp fetch
uv run pytest
uv run ritsu-ui-jp build --weights all
uv run ritsu-ui-jp validate
uv run ritsu-ui-jp audit
uv run ritsu-ui-jp package --out build/local/RitsuSansUIJP-candidate.zip
```

`fetch` checks sources against the SHA-256 hashes in `configs/sources.lock.toml`. `build` reads `configs/recipe.toml` and writes TTF plus a build record to `dist/`, and WOFF2 plus CSS to `dist/web/`. `validate` writes `build/validation.json`. The shaping audit page is `audit/index.html`. `package` writes the prototype ZIP after the internal checks pass.

To confirm reproducibility, compare two builds made in independent directories:

```bash
uv run ritsu-ui-jp repro
```

The December 6 prototype passed **214** internal checks, with **3** not run, and **1,449** fonts passed OTS. Two clean builds and the packaged tree of **1,451** files matched. FontBakery warnings and what was rechecked are in the [verification record](configs/verification-2026-12-06.md). Per-check results and hashes are in the [evidence](docs/evidence/2026-12-06/readme.md).

- [Product specification](docs/font-spec.md)
- [Build and validation specification](docs/build-spec.md)
- [Working agreement](AGENTS.md)

GitHub Actions runs source fetch and pytest on push and pull request. A manual run can check Regular, all seven weights with external checks, or full-tree reproducibility.

Inspect generated fonts without installing them on the operating system.

## License

The fonts are SIL OFL 1.1. Tools, tests, and the configuration and documents written in this repository are MIT (`LICENSE`). `data/web-slices.txt` is Apache-2.0.

---

# Ritsu Sans UI JP / 律ゴシック UI

律ゴシック UI は、日本語の画面向けプロポーショナル・サンセリフです。仮名と和文約物は、詰めた送りを最初から持っているので、メニュー、フォーム、表、通知、ファイル名が UI のサイズでもコンパクトに収まります。漢字・仮名・欧文は一つのファミリーです。半角の英数字は比例幅のままです。

**現行は意匠承認済みの試作であり、公開版ではありません。** 静的 TTF を7ウェイトと、文字を落とさない分割 WOFF2 を生成します。Windows 11 の一部環境でのウェイト選択と、Chromium で切片をまたぐ組版には、まだ課題があります。[Windows 実機の記録](docs/evidence/windows-2026-12-06/readme.md)

![律ゴシック UI Regular と源ノ角ゴシック JP Regular の12・14・16pxの比較](docs/assets/regular-comparison.png)

![Thin 100、Light 300、DemiLight 350、Regular 400、Medium 500、Bold 700、Black 900 の14px比較](docs/assets/weights.png)

## 用途

デスクトップ、スマートフォン、Web のメニュー、フォーム、表、通知、日時、ファイル名、短い本文向けです。日本語の字形、小さいサイズでの読みやすさ、仮名の密度、和文の横に自然に並ぶ欧文を優先します。

## 特徴

- **画面の密度が既定。** 仮名199字はヒカリ角ゴ J Condensed の輪郭に、そのプロポーショナルな位置と送りを一度焼き込んでいます。和文約物は源ノ角ゴシック JP の送りを同じように詰めます。全角数字と全角空白は 0.85 em で、全角数字10字の幅は揃います。半角英数字は比例幅のままです。アプリが `palt` を有効にする必要はありません。幅を戻す機能は外してあります。
- **一つのファミリーで、実在するマスターだけ。** 漢字、日本語の既定字形、半角欧文は源ノ角ゴシック JP です。ウェイトは Thin 100、Light 300、DemiLight 350、Regular 400、Medium 500、Bold 700、Black 900 の7つです。実マスターがあるものだけ作ります。可変フォントも、合成した太字もありません。
- **日本語のまま組める。** 必須の漢字と非漢字、源ノ角ゴシック JP の異体字シーケンス、縦書きの代替字形を残します。言語を指定したときだけ地域別字形 `locl` に切り替わり、指定がなければ日本語のままです。結合記号の配置 `mkmk` を含み、仮名のカーニングはヒカリ角ゴから組み直しています。絵文字は OS のフォールバックを使います。
- **文字を落とさない Web 分割。** 合格した TTF を、文字を削らず `unicode-range` で WOFF2 に割ります。切片は重ならず、合わせると TTF の cmap と送りに一致します。CSS が、ページに必要な切片を選びます。
- **行箱が動かない。** 横書きの行の寸法は源ノ角ゴシック JP に合わせ、ウェイトを替えても同じです。縦書きは源ノ角ゴシックの代替字形と縦の送りを維持します。

## 生成と検証

開発環境は WSL2/Linux、Python 3.14、uv です。依存の導入は初回だけです。

```bash
uv sync --locked
uv run ritsu-ui-jp fetch
uv run pytest
uv run ritsu-ui-jp build --weights all
uv run ritsu-ui-jp validate
uv run ritsu-ui-jp audit
uv run ritsu-ui-jp package --out build/local/RitsuSansUIJP-candidate.zip
```

`fetch` は `configs/sources.lock.toml` の SHA-256 で素材を照合します。`build` は `configs/recipe.toml` を読み、`dist/` に TTF と生成記録、`dist/web/` に WOFF2 と CSS を書きます。`validate` の結果は `build/validation.json`、組版を確認する監査ページは `audit/index.html` です。`package` は内部検査のあと、試作 ZIP を書きます。

再現性は、独立したディレクトリでビルドした2回分を照合して確認します。

```bash
uv run ritsu-ui-jp repro
```

12月6日の試作は、内部検査 **214件合格・未実施3件**、OTS **1,449フォント合格** です。クリーンビルド2回と、配布用データの **1,451ファイル** が一致しました。FontBakery の警告と再検査の扱いは [検証記録](configs/verification-2026-12-06.md)、個別結果とハッシュは [検証データ](docs/evidence/2026-12-06/readme.md) にあります。

- [製品仕様](docs/font-spec.md)
- [生成・検証仕様](docs/build-spec.md)
- [作業規約](AGENTS.md)

GitHub Actions は push と pull request で素材取得と pytest を実行します。手動実行では Regular の確認、全7ウェイトと外部検査、全ファイルの再現性検査を選べます。

生成したフォントは、OS にインストールせずに確認します。

## ライセンス

フォントは SIL OFL 1.1 です。生成ツール、テスト、このリポジトリで書いた設定と文書は MIT（`LICENSE`）です。`data/web-slices.txt` は Apache-2.0 です。
