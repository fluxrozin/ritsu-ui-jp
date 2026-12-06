# 律ゴシック UI — 生成・検証仕様

状態：製品候補の設定は `configs/recipe.toml`。製品の条件は `font-spec.md` に従う。生成ツールはこのフォント専用。

## 1. 構成

- WSL2 Ubuntu 上の Linux、Python 3.14、uv。依存は fontTools、uharfbuzz、freetype-py、Brotli、skia-pathops、pytest。OTS と FontBakery は専用環境で別に実行する。Windows は描画の確認環境。
- `configs/sources.lock.toml`：配布 URL、版、SHA-256。ハッシュが違うファイルは使わない。取得物は暗黙に更新しない。
- `configs/recipe.toml` が生成設定。未知の処理の種類はビルドを止める。
- 生成ツール、テスト、このリポジトリで書いた設定と文書は MIT。本文は `LICENSE`。フォント生成物は SIL OFL 1.1。`data/web-slices.txt` は Apache-2.0。
- `data/corpus.txt` は見本文であり、文字集合の定義ではない。文字集合はロックした UCD と素材の cmap から毎回計算する。`data/web-slices.txt` は Web 分割の符号位置で、ライセンスは `data/web-slices.LICENSE`。プロパティ名、追加符号、スタイル名、name テーブルの固定文、必須機能は `configs/recipe.toml` にある。`src/` が生成、`tests/` が契約テスト。`build/`、`dist/`、`audit/` は生成物で、Git の対象にしない。

コマンドは `uv run ritsu-ui-jp` の `fetch`、`inspect`、`plan`、`build`、`validate`、`audit`、`package`、`repro`。

## 2. ビルドの手順

製品候補の各ウェイトは、次の順で一つの静的 TTF にする。

1. 源ノ角ゴシック JP の CFF を読み、グリフ順を保って TrueType にする。許容誤差はレシピの `curves.max_error`。
2. 仮名199字をヒカリ角ゴの輪郭と `palt` で置き、横書き cmap の対象グリフには源ノ角ゴシックの `palt` を一度焼く。全角数字を 0.85 em にし、全角空白の送りを 0.85 em にする。
3. 必須漢字のうち JP に無い字を先に、続けて任意差分を、源ノ角ゴシック日本語版から足す。1 字につきグリフを 1 つ足し、この追加では 65,535 を超えない。必須が収まらなければ止める。
4. JAN 以外の `locl` と行き先グリフを、同じウェイトの源ノ角ゴシック日本語版から写す。この追加は手順 3 の停止のあとで、最終グリフ数は `validate` が 65,535 以下かを見る。
5. cmap に無い記号を、レシピの記号素材の順に、63,000 グリフまで足す。
6. M PLUS U から `mkmk` を写す。カーニングは仮名が絡む組だけヒカリ角ゴにし、ほかは源ノ角ゴシックを残す。`palt` `halt` `vpal` `vhal` `hwid` `fwid` `pwid` を外す。
7. 名前、ウェイト、行箱を設定し、一時ファイルへ書く。フォント内の作成・更新時刻は TTF と WOFF2 ともに 1970-01-01 UTC に固定する。TTF を読み戻せたら出力先へ移し、同じ TTF から Web 用 WOFF2 を unicode-range で割る。CSS を書けたら、その面の一枚 WOFF2 は残さない。

素材に無い仮名199字、未対応の処理、必須漢字が上限に収まらない場合は失敗とする。200 と 800 は作らない。GID が素材間で同じとは仮定しない。

## 3. 検査

`validate` が各 TTF に対して記録するもの。

| 検査                 | 合格                                                                                                                                                             |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 必須漢字・必須非漢字 | 源ノ角ゴシック JP と Unihan から独立に計算した集合が cmap にある                                                                                                 |
| コーパス             | `data/corpus.txt` の文字が cmap にある                                                                                                                           |
| 輪郭                 | 必須文字が `.notdef` や空輪郭ではない                                                                                                                            |
| グリフ数             | 65,535 以下                                                                                                                                                      |
| UVS                  | 源ノ角ゴシック JP の UVS と一致                                                                                                                                  |
| 機能                 | `kern` `ccmp` `mark` `locl` `mkmk` があり、外すと決めた機能が残っていない                                                                                        |
| 名前                 | 英語の組版ファミリー名に Ritsu Sans UI JP があり、name ID 1 に Noto が無い                                                                                       |
| 著作権・結合記号     | name ID 0 は素材の表記と一致。囲み結合記号は送りを保ち、GDEF の mark class に入る                                                                                     |
| 送り                 | 漢字は 1 em。仮名と palt 対象は、その素材を HarfBuzz で `palt` を組んだ advance と placement。全角空白と全角数字はレシピの値。半角数字は源ノ角ゴシック JP のまま |
| ウェイト番号         | `usWeightClass` がレシピの番号と一致                                                                                                                             |
| テーブル順           | GSUB と GPOS の script、言語、feature がタグ順。地域別言語に `ccmp` と `vert` が残る                                                                             |
| 地域別字形           | 出力 cmap にある地域別 `locl` の行き先が、日本語版の置換と一致                                                                                                   |
| カーニング           | 仮名が絡まない組は源ノ角ゴシックのグリフ名と値。仮名が絡む組はヒカリ角ゴ。`/A`、`Б…`、`すヘ` は組版の調整値でも比べる                                            |
| 縦書き               | 共有グリフの縦送りが源ノ角ゴシック JP と一致。仮名の縦原点も一致。`ja`、`zh-Hans`、`zh-Hant`、`zh-HK`、`ko` の縦組版が素材と一致                                 |
| 組版                 | `か` と結合用半濁点は `ccmp` 有効時に 1 グリフ、無効時に 2 グリフ。`mkmk` のオンとオフで位置が変わる                                                            |
| Web                  | 切片の cmap・UVS の和と各符号の送りが TTF と一致する。仮名の切片でも `ccmp` が働き、CSS の unicode-range と `font-weight` は切片と一致する                         |
| ウェイト間           | cmap が一致                                                                                                                                                      |
| ウェイト             | レシピの公開面が過不足なくある                                                                                                                                   |
| 生成物               | ディスク上の TTF、Web 切片、CSS、`index.json` の SHA-256 が、直前の `build.json` と一致                                                                          |

`validate` は FAIL があると終了コード 1 で戻る。`windows`、`android-ios`、`visual-approval` は NOT_RUN として残す。OTS と FontBakery の結果は外部検査の記録で確認する。

`audit` は `build/validation.json` を読み、検査対象ディレクトリ内の切片を使った組版と検査行を `audit/index.html` に書く。行間の節は合否を出さない。TTF を測り直さない。JSON が無いときはその旨を書き、検査行を作らない。PNG は書かない。OTS、FontBakery、repro の合否はこのページに書かない。

`repro` は `build/repro-a` と `build/repro-b` で 2 回ビルドし、TTF、Web 切片、CSS、`index.json` の SHA-256 を比べる。一致しないときは失敗。2026-12-02 の記録は `configs/repro-2026-12-02.md`。`package` は内部検査を通った TTF とインデックス記載の WOFF2、CSS、インデックス、配布用 README、ライセンス、`SHA256SUMS` を `build/RitsuSansUIJP-candidate.zip` にまとめる。

期待する送りは、生成時の割当表ではなく、固定した素材を HarfBuzz で組んだ `palt` の advance と placement から計算する。テストの期待値を、不具合に合わせて書き換えない。ビルド開始時に、開く素材をロックのハッシュ、またはヒカリ角ゴの ZIP の中身と照合する。

## 4. 設定

送り、素材パス、処理の種類は `configs/recipe.toml` にある。処理の種類を未知の値にするとビルドは止まる。

### 外部検査

OTS 9.2.0 は全 TTF・全 WOFF2、FontBakery 1.1.0 の Universal プロファイルは全 TTF に実行する。デスクトップ用 TTF の上限は 20 MiB とし、Web にこの上限を適用しない。TrueType 命令を入れない製品仕様に従い、`smart_dropout` の `lacks-smart-dropout` は警告として記録する。FontBakery のネットワーク検査も実行し、未解決 FAIL・ERROR の有無を JSON で確認する。

```bash
uv venv --python 3.12 build/external/fontbakery
uv pip install --python build/external/fontbakery/bin/python fontbakery==1.1.0 opentype-sanitizer==9.2.0
build/external/fontbakery/bin/python - <<'PY'
from pathlib import Path
import ots

dist = Path("dist")
fonts = sorted(dist.glob("RitsuSansUIJP-*.ttf"))
web_fonts = sorted((dist / "web").glob("RitsuSansUIJP-*.woff2"))
if not fonts or not web_fonts:
    raise SystemExit("検査対象の TTF または WOFF2 がありません")
for path in fonts + web_fonts:
    print(path, flush=True)
    ots.sanitize(str(path), "/dev/null", check=True)
PY
build/external/fontbakery/bin/fontbakery check-universal \
  --configuration configs/fontbakery-ttf.toml \
  --json build/external/fontbakery.json dist/RitsuSansUIJP-*.ttf
```

同じ試作の `audit` を使い、Windows の Chromium で、切片をまたぐ結合・カーニングと日本語異体字の表示を確認する。明示のない公開と Git 操作はしない。

## 5. 先行技術

採用した素材の権利はロックと OFL で確認する。次は手法の参照であり、コードの流用は別途確認する。

- [Source Han Sans](https://github.com/adobe-fonts/source-han-sans)、[Noto CJK](https://github.com/notofonts/noto-cjk)：地域 face、文字集合、レイアウト。製品候補の漢字は Source Han Sans 2.005。
- [Glow Sans](https://github.com/welai/glow-sans)：仮名の `palt` を既定の送りにする。製品候補の仮名は J Condensed v0.93。
- [M PLUS](https://github.com/coz-m/MPLUS_FONTS)：`mkmk`。仮名と英数字の候補としては不採用。
- [BIZ UD](https://github.com/googlefonts/morisawa-biz-ud-gothic)：比較のみ。製品候補には使わない。
- [Tsim Sans](https://github.com/blueset/tsim-sans)、[Notofit JP](https://github.com/PocoPota/notofit-jp)、[PlemolJP](https://github.com/yuru7/PlemolJP)、[Bizin Gothic](https://github.com/yuru7/bizin-gothic)、[UDEV Gothic](https://github.com/yuru7/udev-gothic)：合成と幅調整の参照。製品候補の素材ではない。
- [OpenType](https://learn.microsoft.com/en-us/typography/opentype/spec/)、[UCD](https://www.unicode.org/reports/tr44/)、[SIL OFL](https://openfontlicense.org/)、[fontTools](https://fonttools.readthedocs.io/)。
