# 律ゴシック UI / Ritsu Sans UI JP

日本語 UI 向けの静的プロポーショナル書体です。この ZIP は内部検査を通過した試作です。正式公開版の承認と実機確認は未了です。

## 収録と利用

- TTF は Thin (100)、Light (300)、DemiLight (350)、Regular (400)、Medium (500)、Bold (700)、Black (900) の7ウェイトです。
- Web では `web/RitsuSansUIJP.css` と同じディレクトリに WOFF2 を配置し、`Ritsu Sans UI JP` を指定します。CSS が必要な文字の切片を選択します。
- 必須漢字・必須非漢字、源ノ角ゴシック JP の日本語異体字シーケンス、縦書き代替を収録します。日本語の仮名と和文約物は詰めた送りが既定です。半角数字は比例幅、全角数字は 0.85 em です。
- 補助記号の一部は未収録です。絵文字はアプリや OS のフォールバックを使います。等幅数字・斜線付きゼロの切り替え機能とヒントは収録していません。Web の切片をまたぐ組版と、小サイズでの表示には実機確認が残っています。

## 素材と改変

源ノ角ゴシック JP とその日本語版を TrueType に変換し、ヒカリ角ゴ J Condensed の仮名とカーニング、M PLUS U の結合記号配置、Noto の補助記号を組み合わせています。仮名・約物の字送りと全角数字・空白の送りを調整し、地域別字形を追加しました。著作権表記とフォントの SIL OFL 1.1 本文は `OFL.txt` にあります。

Web 分割には Google Fonts の `nam-files` にある `slices/japanese_default.txt` の符号位置を使っています。Copyright Google LLC and nam-files contributors. Apache-2.0 本文は `web/web-slices.LICENSE` にあります。

ZIP を展開したディレクトリで `sha256sum -c SHA256SUMS` を実行すると、内容を確認できます。
