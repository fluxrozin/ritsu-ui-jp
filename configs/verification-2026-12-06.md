# 試作の検証記録（2026-12-06）

ロック済み素材と `configs/recipe.toml` で全7ウェイトを生成した。2回のクリーンビルドは、それぞれ空の出力先と作業ディレクトリで、ウェイトごとの処理を並行実行した。生成処理は通常の `build_all` と同じ。2回分と `dist/` を照合し、TTF 7枚、WOFF2 1,442枚、CSS、インデックスの計1,451ファイルで SHA-256 が一致した。

| 検査 | 結果 |
| --- | --- |
| pytest | 37件合格 |
| 内部検査 | 214件合格、失敗0件、実機関連の未実施3件 |
| OTS 9.2.0 | TTF と WOFF2 の計1,449ファイル合格 |
| 試作 ZIP | `SHA256SUMS` の1,455件を ZIP 内の実データと照合。不一致0件 |

全7面の必須文字に欠落はない。修正前との TTF テーブル比較で差異があったのは `GDEF`、`name`、`head` の日時とチェックサムだった。囲み結合記号の GDEF 分類を修正し、送りは保持した。M PLUS U は固定した OFL の2021年表記と、採用バイナリの2025年表記を両方記録した。

試作 ZIP は `build/RitsuSansUIJP-candidate.zip`。監査ページは `audit/index.html`。検査結果は `build/validation.json`、全ファイルの再現照合は `build/external/repro-final.json`、OTS の全件結果は `build/external/ots-final.json` にある。

Windows、Android、iOS での実機確認は未実施。旧仕様 v0.1.0 の原本は Git 履歴と Google Drive の書体名・ファイル名による探索で見つからなかった。Git に残る v0.3.0 の冒頭に原本未取得の記録がある。

## 意匠承認

2026-12-06、利用者が現行試作の意匠を承認した。提示した見本は、現行 Regular と源ノ角ゴシック JP Regular の12・14・16px比較、および現行全7ウェイトの14px比較。見本は FreeType で描画した。

承認対象は全7ウェイトを含む試作 ZIP `build/RitsuSansUIJP-candidate.zip`。SHA-256 は `bc5ca3b0c336790d97af1e238e154f431cae86f2f04a36e082a6967ef8a4407c`。公開前に Windows 11 での実機確認が残る。

## FontBakery

固定版 1.1.0 の Universal で全7 TTF の817件を検査した。全項目の原記録と個別の再検査を照合した結果は PASS 444件、WARN 84件、INFO 25件、SKIP 264件、未解決 FAIL・ERROR 0件。デスクトップ用 TTF のサイズ上限は承認済みの 20 MiB。

- PyPI の一時的な名前解決失敗は、名称照会も含めた14件の直列再検査ですべて合格した。
- `head` のゼロ日時を固定の 1970-01-01 UTC に改めた。日時とチェックサムだけを変更した TTF は `ttx_roundtrip` が全7面で合格し、最終レシピで再生成した TTF と SHA-256 が一致した。
- `smart_dropout` は比較結果と利用者の承認に従い、命令なし TTF に対する `lacks-smart-dropout` のみ警告扱いで再実行した。全7件を警告として記録した。

原記録と再検査結果は `build/external/fontbakery*.json`、照合結果は `build/external/fontbakery-summary.json` にある。

## Smart dropout の比較

Regular の試作に SCANCTRL と SCANTYPE の `prep` 命令を追加し、必要な `maxp.maxStackElements` を設定した。輪郭とフォントに格納される送りは現行 Regular と一致した。試作は OTS と FontBakery の `smart_dropout` に合格した。

FreeType 2.13.2 で各サイズ1,410字を12〜16pxで比較した。数字は5サイズにおける、1サイズ当たりの最小・最大。

| FreeType の設定 | ピクセルが変わった字数 | 描画時に送りが変わった字数 |
| --- | ---: | ---: |
| 既定のグレースケール | 1,374〜1,378 | 15〜26 |
| 既定の白黒 | 1,378〜1,389 | 20〜28 |
| 自動ヒントなしのグレースケール | 0 | 0 |
| 自動ヒントなしの白黒 | 1,178〜1,295 | 0 |

既定描画での送りの差は最大2px。比較結果は `build/dropout-comparison/comparison.json`、白黒の拡大例は `build/dropout-comparison/mono-comparison.png` にある。承認を得て現行の命令なし TTF を維持し、`lacks-smart-dropout` を警告として記録した。
