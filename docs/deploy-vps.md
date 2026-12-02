# 検証・本番のVPS配置

| 環境 | 公開URL | Composeプロジェクト | ホスト側ポート例 |
| --- | --- | --- | --- |
| 検証 | `https://trial.tix.qlcle.net` | `tix-trial` | 15050 |
| 本番 | `https://tix.qlcle.net` | `tix-prod` | 15051 |

既存のDocker対応VPSとホスト上で稼働するCaddyを想定します。Caddy自体がコンテナの場合は、そのCaddyが到達できるDockerネットワークにアプリをつなぎ、Docker内部のアドレスへ転送します。作業前に既存のDNS、ポート利用状況、Caddyの構成とディスク空き容量を確認してください。

## 検証の起動

1. 検証ドメインのDNSをVPSに向けます。公開先から到達できるアドレスのレコードを使います。
2. VPSの検証用チェックアウトで、検証するコミットを選びます。
3. リポジトリ外の環境ファイルを権限0600で作り、下記を設定します。`TIX_SECRET` には `python -c 'import secrets; print(secrets.token_hex(32))'` の出力を使います。

```dotenv
TIX_PUBLIC_ORIGIN=https://trial.tix.qlcle.net
TIX_PORT=15050
TIX_SECRET=<検証専用のランダム値>
```

```sh
docker compose --env-file "$TIX_TRIAL_ENV" -p tix-trial up -d --build
docker compose --env-file "$TIX_TRIAL_ENV" -p tix-trial exec web python -m tix group qlcle QLCLE
docker compose --env-file "$TIX_TRIAL_ENV" -p tix-trial exec web python -m tix event trial qlcle '新スマチェキ検証'
docker compose --env-file "$TIX_TRIAL_ENV" -p tix-trial exec web python -m tix staff operator01
docker compose --env-file "$TIX_TRIAL_ENV" -p tix-trial exec web python -m tix assign trial operator01
```

`TIX_TRIAL_ENV` は作成した環境ファイルの絶対パスです。ホストで動くCaddyの既存設定に、検証サイトを追加します。

```caddyfile
trial.tix.qlcle.net {
    reverse_proxy 127.0.0.1:15050
}
```

設定を検証してから、既存環境の手順でCaddyを再読み込みします。アクセスログを使う場合はチケットURLと認証ヘッダーを残さない設定にします。ログインのレート制限は導入先の公開経路で設定します。期限切れ写真の削除は `docker compose --env-file "$TIX_TRIAL_ENV" -p tix-trial exec -T web python -m tix purge` を日次実行する運用です。

## 実機確認と本番への反映

- 検証ではテスト写真を使い、iPadでQRを読み、撮影済み写真を複数選択して登録します。別スマホで同じQRから閲覧・保存し、評価用で担当外の端末から画像を取得できないことも確認します。このCompose構成ではAIを無効にしています。実送信は[起動・運用ガイド](smacheki-mvp.md#撮影コメント)のワーカー設定を別途適用して確認します。
- 合格したコミットを記録し、そのコードを本番用の別チェックアウトから展開します。本番は専用の秘密鍵、ポート、Composeプロジェクト、データボリュームで起動し、本番用イベントを新規登録します。発行済みのQRには発行元のドメインが含まれるため、本番用のQRは本番側で発行します。
- 次のバージョンもまず検証へ反映します。本番更新前に稼働中のコミットとデータベースのバックアップを記録し、戻す場合は旧コミットとのデータ互換性を確認します。
