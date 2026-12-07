# シネマ・バズ週報

TMDB(The Movie Database)で人気の映画を、国別にTOP10で表示するアプリです。毎週の結果をSQLiteに蓄積し、過去の週も見られます。
必要なAPIキーは **TMDBの1つだけ**(無料)。Python 3.9以上で動き、追加のライブラリは不要です。

## すぐ試す(APIキー不要)

```
python3 -m moviebuzz collect --demo --weeks 3   # 架空データを3週ぶん保存
python3 -m moviebuzz serve                      # http://localhost:8000
python3 -m unittest discover -s tests           # テスト
```

## 順位の決め方

| ランキング | 対象 | 並び順 |
|---|---|---|
| 世界全体 | TMDBの「今週のトレンド」作品 | TMDBの人気スコア(popularity) |
| 国別 | その国で直近90日に劇場公開された作品 | TMDBの人気スコア(popularity) |

- 人気スコアはTMDBが閲覧・検索・評価などから算出する値で、**世界共通**です。国別ランキングは「その国で最近公開された作品の中で、世界的に人気が高い順」であり、その国の人々だけの人気ではありません。
- 国ごとの違いは、公開されている作品の違いから生まれます。
- 「注目の理由」は、公開からの日数・前回比・評価をTMDBの値から文章にしたものです(AIによる要約や、SNSの投稿の分析ではありません)。
- 監督・出演者・公式サイトはTMDBの作品情報です。Wikipediaは題名で検索するリンクで、題名が記事名と完全に一致する場合は記事に直接移動します(一致しない作品では検索結果が開きます)。
- 90日の期間は `moviebuzz/config.py` の `RELEASE_WINDOW_DAYS`、国の一覧は `COUNTRIES` で変えられます。

## Androidで使う(サーバー不要・GitHubを使う方法)

毎週の集計をGitHub Actionsに任せ、結果をGitHub Pagesの静的ページとして公開します。
スマホのChromeで開き、「ホーム画面に追加」するとアプリのように使えます。

1. GitHubで新しいリポジトリ(Public)を作る
2. zipの中身をリポジトリにアップロードして Commit
3. 「Add file → Create new file」で `.github/workflows/weekly.yml` を作り、`setup/weekly.yml` の中身を貼り付けて Commit
4. 「Settings → Secrets and variables → Actions」で `TMDB_TOKEN` を登録
5. 「Actions → weekly → Run workflow」を押す(最初は「デモ」にチェックを入れると、キーなしで試せる)
6. 「Settings → Pages」で、Branch を `main`、フォルダを `/docs` にして Save
7. 出てきたURLをAndroidのChromeで開き、「ホーム画面に追加」

本番にするには、Run workflow を **デモのチェックなし**で実行します(以後は毎週月曜9時に自動実行)。
デモを試した後は、リポジトリの `demo.db` を削除しておくと、架空の週がDBに残りません。

## TMDBのAPIキー

1. TMDBのアカウントを作り、「設定 → API」から申請する(無料・非商用)
2. 「API キー」または「API 読み取りアクセストークン」を `TMDB_TOKEN` に入れる(`.env` またはGitHubのSecrets)

TMDBの利用条件: 非商用のみ無料で、商用利用はライセンスが必要です。画面には「This product uses the TMDB API but is not endorsed or certified by TMDB.」の表記を入れています。TMDBのロゴも表示する決まりがあるため、公開する場合はTMDBのサイトからロゴを入手して画面に追加してください。

## 仕組み

1. 世界全体はTMDBのトレンド、国別は `discover` で国ごとの公開作品を取得し、人気スコア順の上位10作品を選ぶ
2. 初めて出た作品(30日以内に取得済みでないもの)は、監督・出演者・公式サイトを取得して `movies` に保存する
3. `weekly_rankings` に `week_end`(実行日)・国・順位で保存する。同じ週を再実行すると置き換わる
4. 1つの国で取得に失敗しても、他の国は続き、失敗した国は前回保存ぶんが残る(`runs` に記録)

テーブル: `movies` / `weekly_rankings` / `runs`。毎週の実行はTMDBの数十回の呼び出しで終わり、無料の範囲に収まります。
