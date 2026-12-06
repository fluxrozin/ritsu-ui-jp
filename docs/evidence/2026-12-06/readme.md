# 2026-12-06 の試作検証データ

[検証記録](../../../configs/verification-2026-12-06.md) に対応する記録です。対象は `89b847ffeaa138fea8b5117968f5f464e5f117ba` の試作で、[manifest.json](manifest.json) に当時の入力と意匠承認済み ZIP の SHA-256 を収録しています。記録中の作業ディレクトリはリポジトリからの相対表記です。

| 記録 | 内容 |
| --- | --- |
| [validation.json](validation.json) | 内部検査214件合格、失敗0件、未実施3件 |
| [reproducibility.json](reproducibility.json) | 独立した2回のクリーンビルドと `dist/` で一致した1,451ファイルの SHA-256 |
| [ots.json](ots.json) | OTS 9.2.0 による1,449ファイルの終了コードと SHA-256 |
| [fontbakery-summary.json](fontbakery-summary.json) | FontBakery 1.1.0 Universal の集計。警告84件、再検査後の未解決 FAIL・ERROR 0件 |
| [dropout-comparison.json](dropout-comparison.json) | smart dropout 命令の有無による FreeType 描画と送りの比較 |

見本は意匠承認済み ZIP の TTF とロック済みの源ノ角ゴシック JP Regular から描画しています。素材取得後、当該 ZIP を `build/RitsuSansUIJP-candidate.zip` に置くと、`uv run scripts/render-specimens.py` で再描画できます。
