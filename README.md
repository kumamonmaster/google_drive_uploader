# Google Drive Controller

Google ドライブのファイルを、パス指定で操作する Python プログラムです。

```python
from GoogleDriveController import GoogleDrive

with GoogleDrive("backup/memo.txt") as drive:
    drive.write("1行目\n")             # 無ければフォルダごと作成
    drive.write("2行目\n", mode="a")   # 追記
    print(drive.read())
```

## ファイル構成

| ファイル | 役割 |
|---|---|
| `GoogleTokenController.py` | トークンの取得・保存・定期更新 |
| `GoogleDriveController.py` | ドライブのファイル操作 |
| `main.py` | ドライブへ書き込んでダウンロードするサンプル |
| `test.py` | ローカルの CSV をドライブへ入れ替えるサンプル |

## インストール

```
pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib send2trash
```

`send2trash` は `test.py` だけで使います。

## 初回の準備

1. [Google Cloud Console](https://console.cloud.google.com/) でプロジェクトを作成する
2. **Google Drive API** を有効にする
3. OAuth 同意画面を設定し、OAuth クライアント(デスクトップアプリ)を作成する
4. JSON をダウンロードし、`credentials.json` の名前でこのフォルダに置く
5. プログラムを実行し、ブラウザで認証する

詳しい手順は、`credentials.json` が無い状態で実行すると表示されます。

## 使い方

### `GoogleDrive` の引数

| 引数 | 型 | 初期値 | 説明 |
|---|---|---|---|
| `driveFile` | `str \| None` | `None` | `read` / `write` の対象 |
| `updateTime` | `int` | `3000` | トークンの更新間隔[秒] |
| `saveToken` | `bool` | `True` | トークンをファイルに保存するか |

### パスの指定方法

| 書き方 | 意味 |
|---|---|
| `memo.txt` | マイドライブ直下のファイル |
| `backup/2026/a.csv` | マイドライブからの階層 |
| `/` | マイドライブ直下 |
| `id:フォルダID` | ID で直接指定 |
| `id:フォルダID/a.csv` | ID のフォルダからの階層 |

フォルダ ID は、ブラウザでフォルダを開いたときの URL の `folders/` より後ろの部分です。
共有されただけのフォルダや共有ドライブは、`id:` で指定してください。

### メソッド

| メソッド | 戻り値 | 説明 |
|---|---|---|
| `read(encoding="UTF-8")` | `str \| bytes` | `driveFile` を読み込む |
| `write(data, mode="w", encoding="UTF-8")` | `None` | `"w"` は上書き、`"a"` は追記 |
| `upload(src, dist)` | `str`(ファイル ID) | アップロード(同じ名前は上書き) |
| `download(src, dist)` | `Path`(保存先) | ダウンロード |
| `ls(target="/")` | `list[dict]` | 一覧を表示する |
| `mkdir(path)` | `str`(フォルダ ID) | 途中も含めてフォルダを作成する |
| `delete(target, keep=(), permanent=False)` | `list[str]`(削除した名前) | 削除する |
| `open(driveFile)` | `None` | 対象のファイルを切り替える |
| `close()` | `None` | 対象のファイルを閉じる |

バイナリは `encoding="bin"` を指定します。

```python
with GoogleDrive() as drive:
    drive.upload("data.csv", "backup/")   # 末尾の / はフォルダ指定
    drive.download("backup/data.csv", ".")
    drive.ls("backup")
```

### `delete` の動作

| `target` の種類 | 削除するもの |
|---|---|
| フォルダ | 中身すべて(フォルダ自体は残る) |
| ファイル | そのファイル |

初期状態ではゴミ箱へ移動します。`permanent=True` は**完全削除で、元に戻せません**。
ルートフォルダ(`/`)は指定できません。直下のファイルは `drive.delete("memo.txt")` のように削除できます。

## `main.py`

```
python main.py
```

| 順番 | 処理 |
|---|---|
| 1 | マイドライブ直下の `Hello.txt` に `Hello World` を書き込む(無ければ作成、あれば上書き) |
| 2 | `Hello.txt` をカレントフォルダの `Hello_World.txt` としてダウンロードする(あれば上書き) |

## `test.py`

実行前に、`LOCAL_FOLDER` と `DRIVE_FOLDER` を自分の環境に合わせて書き換えてください。

```
python test.py
```

> **注意**
> `DRIVE_FOLDER` 内の、今回アップロードしていないファイルとフォルダは**すべてゴミ箱へ移動します**。
> アップロードしたローカルの CSV もゴミ箱へ移動します。

## 認証情報の扱い

| `saveToken` | 起動時 | 終了時 |
|---|---|---|
| `True` | 保存済みのファイルを使う(使えなければ認証) | ファイルを残す |
| `False` | 毎回 JSON の貼り付けと認証 | トークンを無効化して破棄する |

`credentials.json` と `token_drive.json` は**他人に渡さないでください**。
Git を使う場合は `.gitignore` に追加してください。

```
credentials.json
token.json
token_drive.json
*.tmp
```

## 制限事項

- Google ドキュメントやスプレッドシートなどの読み書きとダウンロードはできません。
- 同じ階層に同じ名前が複数ある場合は、誤操作を防ぐためエラーになります。
- 追記はファイル全体を読み込んで上書きするため、大きなファイルには向きません。
