# 律ゴシック UI / Ritsu UI JP

日本語UI向けのオープンライセンス合成フォント。Noto Sans JP の漢字、M PLUS U のかな・欧文、適度な字幅、標準等幅数字、広い実用文字カバレッジを一つの静的ファミリーにまとめる。

このリポジトリは律ゴシック UI の制作専用。公開版ではない。現在の合成はプリセット 1（`configs/presets/1.toml`）で、出力は `dist/presets/1/` です。ひらがなの目標送りは 0.85 em、カタカナは 0.90 em。輪郭が 0.85 em に収まらないひらがなは、側辺を残してそれより広い。カタカナ幅・採用素材・行高・公開ウェイトは未承認。

- [製品仕様](docs/font-spec.md)：何を完成させるか
- [生成・検証仕様](docs/build-spec.md)：制作手順と品質保証
- [作業規約](AGENTS.md)：開発原則と承認境界

フォントのライセンス方針は SIL OFL 1.1。コードのライセンスは未決定。

## 試作の生成

開発環境は WSL2/Linux、Python 3.14、uv。初回だけ依存を入れる。

```bash
uv sync
uv run ritsu-ui-jp fetch
uv run ritsu-ui-jp build --weights all
uv run ritsu-ui-jp validate
uv run ritsu-ui-jp specimen
uv run ritsu-ui-jp package
```

`fetch` は `configs/sources.lock.toml` のハッシュを確認し、無いファイルだけ取得する。`configs/recipe.toml` の `active` が使うプリセットを決める。`build` は `dist/presets/<id>/` に TTF と WOFF2 を書く。`validate` の結果は `build/validation.json`。見本は `specimens/index.html` と PNG。`package` は同じ出力先に `OFL.txt` と `SHA256SUMS` を書く。

次の試行は `configs/presets/1.toml` をコピーし、`active` をその番号に変える。送りや素材パスの変更はそのファイルだけで足りる。処理の種類を未知の値にすると、ビルドは止める。

別ディレクトリでもう一度作り、ハッシュが一致するか見る。

```bash
uv run ritsu-ui-jp build --weights all --out build/repro-b
```

生成したフォントは OS へインストールしない。Windows、Android、iOS ではまだ確認していない。
