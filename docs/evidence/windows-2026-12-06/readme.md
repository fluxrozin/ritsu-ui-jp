# Windows 11 実機での試作確認（2026-12-06）

対象は[意匠承認済み ZIP](../2026-12-06/manifest.json) に収録された TTF・WOFF2 と同じ SHA-256 のファイル。Windows 11 はビルド `10.0.26300.10075`、Chrome は `158.0.8127.108`。DirectWrite はアプリ内の独立したフォント集合を作り、GDI は別プロセスから見えない一時リソースとして読み込んだ。

| 確認 | 結果 |
| --- | --- |
| DirectWrite | `weight-stretch-style` モデルの全9条件で、ウェイト350の要求に300が選ばれた。`typographic` モデルでは350を含む全7ウェイトが要求どおり選ばれた |
| GDI | ウェイトに対応する従来のファミリー名を使い、全7ウェイト・96/120/144 DPI・12/14/16px相当で、要求ウェイトを選択。検査文字列の未収録グリフは0件。行高と送りを記録した |
| Chromium | 100%、125%、150%の倍率すべてで、7ウェイトが検査文字列の切片を読み込んだ。日本語 UI 文字列と異体字の標本は、分割 WOFF2 と単体 TTF のピクセル・測定幅が一致した |
| Chromium の切片をまたぐ組版 | `e` + U+031B ×2 は分割 WOFF2 が約6.21px、単体 TTF が約7.76pxで、ピクセルも異なった。`"À` は幅が一致したがピクセルが異なった。`"Д` は一致した |

[DirectWrite・GDI の測定値](desktop.csv) · [Chromium の測定値](chromium.json)

DirectWrite のウェイト選択と Web の組版差は未解決。デスクトップ全条件での目視による欠け・混植確認も残るため、公開条件の合格は保留する。

## 再確認

- デスクトップは `scripts/windows-check/desktop.cpp` を Windows SDK の開発者コマンドプロンプトで `cl /EHsc /std:c++17 desktop.cpp dwrite.lib gdi32.lib` としてビルドする。ローカルディスクの TTF ディレクトリを引数に `desktop.exe` を実行する。要求ウェイトと実際のウェイトが異なる場合は終了コード1。
- Chromium は `scripts/windows-check/chromium.html` を `dist/` と相対位置を保った状態で開く。ローカル HTTP サーバーを使う場合はルートをリポジトリにする。倍率を変え、ページ末尾の測定値を確認する。
