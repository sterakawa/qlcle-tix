# 新スマチェキ初期版の起動と操作

[検証・本番のVPS配置と更新手順](deploy-vps.md)

## ローカル起動

Python 3.12 を使用します。リポジトリ直下で実行してください。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
umask 077
export TIX_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export TIX_PUBLIC_ORIGIN=http://localhost:5000

python -m tix group qlcle QLCLE
python -m tix event trial qlcle '新スマチェキ検証'
python -m tix staff operator01
python -m tix assign trial operator01
python -m waitress --listen=127.0.0.1:5000 --max-request-body-size=106954752 --call tix:create_app
```

`http://localhost:5000/` でスタッフIDと登録時のパスワードを入力します。担当イベントから通常用または撮影評価用のQRを発行します。通常用QRを参加者に配布します。参加者はQRを読み、ログインなしで写真を選んで登録できます。登録後は別端末から同じQRを開くと写真を閲覧・保存できます。評価用には配布不可の表示があり、写真の登録と閲覧に担当者のログインが必要です。

実機で本番相当の確認をする際は、端末から到達できるHTTPSのオリジンを `TIX_PUBLIC_ORIGIN` に指定し、リバースプロキシから元の Host を渡してください。プロキシのアップロード上限は101 MiBに合わせます。ログにはチケットURL、認証ヘッダー、写真を残さず、`POST /login` をレート制限します。永続ディレクトリに `TIX_DATABASE` の絶対パスを指定し、プロセス再起動でも同じ `TIX_SECRET` を使用します。担当解除は `python -m tix assign trial operator01 --remove` です。そのスタッフの既存セッションでも担当権限を失います。

## 撮影コメント

評価写真はすぐ表示します。AI利用を承認した検証環境で、Webプロセスとワーカーに同じデータベース設定および `TIX_AI_ENABLED=1` を設定します。Webプロセスを起動し直し、別端末または別シェルで同じアプリ用環境変数を読み込んでワーカーを起動します。

```sh
export TIX_AI_ENABLED=1
export TIX_AI_MODEL=gpt-4.1-mini
# OPENAI_API_KEY は秘密管理からワーカープロセスに渡す
python -m tix worker
```

キーはワーカーにだけ渡します。評価用チケットの画像を長辺1024pxのJPEGに縮小し、OpenAI Responses APIにBase64で直接送ります。リクエストには `store: false` を指定します。実データで有効化する前に、[APIのデータ保持条件](https://developers.openai.com/api/docs/guides/your-data/)とQLCLEの写真取り扱いを確認してください。AIは初期状態で無効です。有効化後に登録した評価写真が処理対象です。通常用の写真は送信しません。処理失敗時も写真は閲覧できます。

## 初期設定と本番案

| 項目 | 初期版 |
| --- | --- |
| チケット | 発行から14日。通常用は登録後にアカウント不要。失効すると画像・コメントを含めてアクセスを停止 |
| 写真・コメント | 期限到達時にアクセス停止。日次で `python -m tix purge` を実行し、期限切れの写真とコメントを削除。失効操作は即時削除。チケットの発行履歴は保持 |
| 対応写真 | JPEG・PNG・HEIC/HEIF。1〜5枚、各20 MiB・5,000万画素まで。回転を補正し、位置情報などのメタデータを引き継がず長辺最大2500pxのJPEGとして保存 |
| スタッフ | QLCLEがCLIでイベント、個別ID、担当権限を登録。氏名・住所・メール欄なし。ログインは最大8時間 |
| 保存先 | 初期の1イベントはVPS上の非公開な永続SQLiteを想定。写真をBLOBで管理し、登録確定と同じトランザクションで保存。データベースのバックアップも写真を含むため、バックアップの保持・消去は運用時に決定 |
| 本番未確認 | HTTPS環境、VPSの容量・負荷・バックアップ運用、OpenAIへの実リクエストとコメント品質 |

通常用のQRを知っている人は、最初の1回の写真登録と、登録後の写真の閲覧・保存ができます。誤配布に気づいたら担当イベントからチケットを失効してください。既に保存された写真は端末側に残ります。

## 他サービス向けのチケットAPI

QLCLEが `python -m tix integration-key EVENT_ID` でイベント単位のBearerキーを発行します。

| メソッド | 入力と結果 |
| --- | --- |
| `POST /api/v1/tickets` | JSONで `target_type`、`target_id`、任意の `days`（1〜14）。201で `token`、`state`、`expires`（Unix秒）、対象参照 |
| `GET /api/v1/tickets/<token>` | 同じイベントのキーで照会。期限後は `expired`。他イベントの参照には404 |

このAPIは汎用の対象参照を発行・照会する基盤です。連携側で自サービスの画面とイベント進行を管理します。外部サービス向けの対象確定・失効と、汎用AIコメントの生成・取得APIは後続です。

## 検証

```sh
python -m unittest discover -s tests -v
node --check tix/static/screen.js
```

自動テスト5件が成功しました。HTTPの独立した来場者セッションで未ログインの複数枚登録と別セッションでの受け取り、破損画像からの再試行、二重送信・並行登録、撮影評価用と直接URLの権限、失効・期限切れ、AI遅延・失敗時の閲覧を検証します。AIはテスト用の応答とタイムアウトで検証します。

変更前のブラウザ検証では、ローカルのWaitressとChromiumの2つの独立したモバイル画面で、QR画像のデコード、同じURLでJPEG・HEICの登録と別セッションでの閲覧・保存を確認しました。評価ページでは来場者に写真が表示されず、スタッフ画面にテスト用コメントが自動で追加されました。

iPad・別スマートフォンの実機では、カメラのQR読み取り、Safariの写真ピッカーでの複数選択、端末で撮ったHEICの転送と縦横、別端末での閲覧・保存、QRの紙面での読み取りを確認してください。
