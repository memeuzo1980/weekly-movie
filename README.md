# シネマ・バズ週報

直近1週間にXなどで話題になった映画を、国別にTOP10で表示するアプリです。毎週の結果をSQLiteに蓄積し、過去の週も見られます。
Python 3.9以上で動き、追加のライブラリは不要です。

## すぐ試す(APIキー不要)

```
python3 -m moviebuzz collect --demo --weeks 3   # 架空データを3週ぶん保存(全集計元ぶん)
python3 -m moviebuzz serve                      # http://localhost:8000
python3 -m unittest discover -s tests           # テスト
```

## Androidで使う(サーバー不要・GitHubを使う方法)

毎週の集計をGitHub Actionsに任せ、結果をGitHub Pagesの静的ページとして公開します。自分でサーバーを動かす必要はありません。
スマホのChromeで開き、「ホーム画面に追加」するとアプリのように使えます。

1. GitHubのアカウントを作り、**新しいリポジトリ**(Public)を作る
2. zipを展開し、中身(`moviebuzz` `static` `tests` `setup` `README.md` `.gitignore` など)を、リポジトリの「Add file → Upload files」にドラッグして **Commit**
3. 「Add file → Create new file」で、名前に `.github/workflows/weekly.yml` と入力し(`/`でフォルダが作られます)、`setup/weekly.yml` の中身を貼り付けて Commit
4. 「Settings → Secrets and variables → Actions」で `X_BEARER_TOKEN` `TMDB_TOKEN` `ANTHROPIC_API_KEY` を登録(まず試すだけなら不要)
5. 「Actions → weekly → Run workflow」を押す。**最初は「デモ」にチェック**を入れると、キーなしで架空データの画面ができる
6. 「Settings → Pages」で、Branch を `main`、フォルダを `/docs` にして Save
7. 数分後に出る `https://<ユーザー名>.github.io/<リポジトリ名>/` をAndroidのChromeで開き、メニューから「ホーム画面に追加」(または「アプリをインストール」)

本番に切り替えるときは、Run workflow を **デモのチェックなし**で実行します(以後は毎週月曜9時に自動実行)。

注意: 無料のGitHub Pagesは**公開リポジトリ**が必要で、集計結果とDB(`moviebuzz.db`)が誰でも見られます。Letterboxd・JustWatch・Filmarksのデータ(`imports/`のCSV)は、公開してよい権利があるものだけを置いてください。X APIのデータを公開してよいかは、Xの開発者規約も確認してください。

## 実データで動かす(自分のPC)

1. `.env.example` を `.env` にコピーして3つのキーを入れる
   - `X_BEARER_TOKEN`: X API(有料プラン。recent検索とcounts/recentが使えるもの)
   - `TMDB_TOKEN`: TMDBのAPIキーまたは読み取りアクセストークン(無料)
   - `ANTHROPIC_API_KEY`: 「話題の理由」の要約に使用
2. `python3 -m moviebuzz collect` で集計(毎週月曜に実行する想定)
3. `python3 -m moviebuzz serve` で画面を公開

cron例: `0 9 * * 1 cd /path/to/movie-buzz && python3 -m moviebuzz collect`

## 集計元

話題スコアは、集計元ごとに作品の最大値を100として正規化し、重み付けして合算します(0〜100)。
その国のランキングで値が取れた集計元だけで、重みは合計1に按分されます。

| 集計元 | 取得方法 | 範囲 | 既定の重み |
|---|---|---|---|
| X | X APIで直近7日の投稿数 | 国別(言語で判定) | 0.5 |
| IMDb | 公式の非商用データセット(`title.ratings`)の投票数を毎週保存し、前週との**増加分**を使う | 世界共通 | 0.2 |
| Letterboxd | CSV取り込み | 世界共通 | 0.1 |
| JustWatch | CSV取り込み | 国別 | 0.1 |
| Filmarks | CSV取り込み | 日本のみ | 0.1 |

重みは環境変数で変えられます: `MOVIEBUZZ_WEIGHTS="x=0.6,imdb=0.2"`
使う集計元は `collect --sources imdb,filmarks` のように指定できます(Xは常に使います)。

### IMDb
- ファイルは毎日更新される累計値なので、**初回の実行では差分が出ません**。2回目(5日以上あと)から反映されます。
- スナップショットは候補作品ぶんだけ保存します。初めて候補に入った週は差分なしです。
- IMDbのデータセットは個人・非商用利用向けです。商用で使う場合は、IMDbのライセンスを確認してください。

### CSV取り込み(Letterboxd / JustWatch / Filmarks)
この3つは、公開されている自由に使えるAPIがありません。

- **JustWatch**: APIは契約したコンテンツパートナー向けです。パートナー契約があれば、配信ランキング(Streaming Charts)を取れます。
- **Letterboxd**: APIはOAuth2のクライアントIDとシークレットが必要で、利用の申請が前提です。
- **Filmarks**: 公式APIはありません。利用規約は営利目的の利用に事前の書面承認を求めており、大量アクセスやコンテンツの転載も禁じています。

そのため、手元にあるデータ(契約で受け取ったエクスポート、許可を得て作った集計など)を、次の形式のCSVで取り込めるようにしています。

`imports/<集計元>_<集計日>.csv` 例: `imports/filmarks_2026-12-07.csv`

| 列 | 内容 |
|---|---|
| `tmdb_id` または `imdb_id` | 作品の識別子(どちらか) |
| `value` または `rank` | `value`は大きいほど話題。`rank`を使うと 101−順位 に換算(1位=100pt) |
| `country` | JustWatchのみ。`JP` `US` などの国コード、世界の値は `WW`(省略可) |

ファイルがない週は、その集計元は自動でスキップされます。APIの利用権限が手に入ったら、`moviebuzz/sources.py` の `ImportSource` を、同じ形式の値を返すクライアントに差し替えるだけで済みます。

## 仕組み

1. TMDBから候補作品を集める(世界のトレンド＋各国の上映中作品、上限40件)
2. 各集計元から作品ごとの数値を集め、`source_stats` に保存する
3. 国別と世界全体で、話題スコアの上位10作品を決める
4. 上位作品はXの関連度順ポストをClaudeで要約し、話題の理由にする
5. 監督・出演者・公式サイトはTMDB、Wikipediaは Wikidata(IMDb ID経由)から取得し、30日キャッシュする
6. `weekly_rankings` に `week_end`(実行日)・国・順位で保存。同じ週を再実行すると置き換わる

テーブル: `movies` / `weekly_rankings`(週×国×順位、スコア) / `source_stats`(集計元ごとの生の値) / `imdb_snapshots` / `runs`(実行ログ)

## 制約と注意

- **国の判定**: Xは既定では投稿の言語(`lang:`)で代用します。アメリカ・インド・イギリスは同じ英語なので数が重なります。X APIのプランが `place_country:` に対応していれば `collect --place-country` で国を絞れます。
- **作品名の誤検出**: 短い題名には映画関連語を必須にしていますが、一般語の題名は他の話題が混ざることがあります。
- **API費用と上限**: Xの呼び出し数はおよそ「候補数×(国数+1)」回のcountsと、上位作品ぶんの検索・要約です。多い場合は `--limit` で候補を減らしてください。
- **7日の制限**: X のrecent検索は直近7日までしか遡れないため、毎週実行しないと抜けが出ます。
- 取得に失敗した呼び出しや、読めないCSVは `runs.status='partial'` になり、`note` に内容が残ります。1つの集計元が失敗しても、他の集計元で集計は続きます。
