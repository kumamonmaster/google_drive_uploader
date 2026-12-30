"""
# Google のトークン認証

`GoogleTOKENControl` はトークンの取得・保存・定期更新を行う。

## インストール

```
pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib
```

## 認証情報の扱い

| `saveToken` | 起動時 | 終了時 |
|---|---|---|
| `False` | 毎回ブラウザで認証する | トークンを無効化して破棄する |
| `True` | ファイルから読む(失敗なら未認証) | 何もしない(更新時に保存済み) |
"""

import json
import logging
import os
import threading
from getpass import getpass
from pathlib import Path
from urllib.parse import urlencode

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

class GoogleTOKENControl:
    """
    ## Google のトークン管理

    ### メンバ

    | メンバ | 型 | 説明 |
    |---|---|---|
    | `BASE_DIR` | `Path` | このファイルのフォルダ |
    | `REVOKE_URL` | `str` | トークンを無効化する URL |
    | `OPTIONS` | `dict` | サービスごとのオプション |
    | `SETUP_GUIDE` | `str` | `credentials.json` の取得手順(API 名は置換済み) |
    | `updateTime` | `int` | 更新間隔[秒] |
    | `saveToken` | `bool` | ファイルに保存するか |
    | `option` | `dict` | 選択した `OPTIONS` の値と同じ形式 |
    | `credentials` | `dict \\| None` | OAuth クライアント情報 |
    | `token` | `dict \\| None` | トークン情報。`None` は未認証 |

    ### オプションのキー

    | キー | 型 | 説明 |
    |---|---|---|
    | `api_name` | `str` | 有効にする API 名(手順の表示用) |
    | `scopes` | `list[str]` | 要求する権限 |
    | `credentials` | `dict` | 省略可。無ければ認証時に入力する |
    | `credentials_file` | `Path` | 認証情報の保存先 |
    | `token_file` | `Path` | トークンの保存先 |
    """

    def __init__(self, updateTime=3000, option=None, saveToken=False):
        """
        ## 初期化(認証と自動更新の開始)

        | 引数 | 型 | 初期値 | 説明 |
        |---|---|---|---|
        | `updateTime` | `int` | `3000` | 更新間隔[秒] |
        | `option` | `str \\| dict \\| None` | `None` | `OPTIONS` のキー名か同形式の dict。`None` は `GMAIL_OPTION` |
        | `saveToken` | `bool` | `False` | ファイルの読み込みと保存をするか |
        """
        self.BASE_DIR = Path(__file__).resolve().parent
        self.REVOKE_URL = "https://oauth2.googleapis.com/revoke"
        self.OPTIONS = {
            "GMAIL_OPTION": {
                "api_name": "Gmail API",
                "scopes": ["https://www.googleapis.com/auth/gmail.readonly"],
                "credentials_file": self.BASE_DIR / "credentials.json",
                "token_file": self.BASE_DIR / "token.json",
            },
            "GOOGLE_DRIVE_OPTION": {
                "api_name": "Google Drive API",
                "scopes": ["https://www.googleapis.com/auth/drive"],
                "credentials_file": self.BASE_DIR / "credentials.json",
                "token_file": self.BASE_DIR / "token_drive.json",
            },
        }
        self.updateTime = updateTime
        if option is None:
            option = "GMAIL_OPTION"
        if isinstance(option, str):
            option = self.OPTIONS[option]
        self.option = dict(option)
        self.SETUP_GUIDE = """
========== credentials.json の取得手順 ==========
https://console.cloud.google.com/ を開く

[1] プロジェクトを作る
    プロジェクトの選択 > 新しいプロジェクト
    名前: GoogleTokenController (作成後、このプロジェクトを選択)

[2] {api} を有効にする
    検索窓に「{api}」> 有効にする

[3] 同意画面を設定する
    APIとサービス > OAuth同意画面 > 開始
      アプリ名                  : GoogleTokenController
      ユーザー サポートメール    : 自分のメールアドレス
      [次へ]
      対象                      : 外部
      [次へ]
      連絡先情報                : 自分のメールアドレス
      [次へ]
      ポリシーに同意して「作成」

[4] テスト(使用する)ユーザの登録
    Google Auth Platform > 対象 > テストユーザー > Add users > 自分のメールアドレス

[5] 鍵を作る
    Google Auth Platform > クライアント > クライアントを作成
      種類: デスクトップアプリ
      名前: GoogleTokenController1
    作成 > JSONをダウンロード

[6] 本番環境に変更
    Google Auth Platform > ブランディング > アプリのドメイン
      アプリケーションのホームページ                   : https://xxx.github.io
      [アプリケーションのプライバシーポリシー]リンク    : https://xxx.github.io
    Google Auth Platform > ブランディング > 承認済みドメイン
      承認済みドメイン1                               : xxx.github.io
    Google Auth Platform > ブランディング
      [保存]
    Google Auth Platform > 対象 > 公開ステータス
      [アプリを公開]

ダウンロードした client_secret_xxx.json の中身を下に貼り付ける
(自動読み込みしたい場合は client_secret_xxx.json を credentials.jsonに変更)
=================================================
""".replace("{api}", self.option.get("api_name", "使用する API"))
        self.saveToken = saveToken
        self.credentials = self.option.get("credentials")
        self.token = None
        self._creds = None  # API ライブラリに渡すオブジェクト
        self._lock = threading.Lock()
        self._stop = threading.Event()

        if self.saveToken:
            self._load()
        else:
            self.login()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _load(self):
        """
        ## ファイルからの読み込み

        | 状況 | `self.token` |
        |---|---|
        | 読み込んで更新できた | トークン情報 |
        | ファイルが無い | `None` |
        | 読み込み・認証に失敗した | `None` |

        | 戻り値 | 説明 |
        |---|---|
        | `None` | 結果はメンバに入る |
        """
        try:
            path = self.option["credentials_file"]
            if self.credentials is None and path.exists():
                self.credentials = json.loads(path.read_text(encoding="utf-8"))
            path = self.option["token_file"]
            if not path.exists():
                return
            creds = Credentials.from_authorized_user_info(
                json.loads(path.read_text(encoding="utf-8")),
                self.option["scopes"],
            )
            creds.refresh(Request())  # 使えることを確認する
        except Exception:
            logging.warning("読み込みに失敗しました", exc_info=True)
            return
        self._creds = creds
        self.token = json.loads(creds.to_json())
        self._autosave()

    def login(self):
        """
        ## ブラウザでの認証

        | 戻り値 | 説明 |
        |---|---|
        | `None` | 結果は `self.token` に入る |
        """
        if self.credentials is None:
            print(self.SETUP_GUIDE)
            self.credentials = json.loads(
                getpass("credentials.json の内容を貼り付けて Enter(非表示): ")
            )
        flow = InstalledAppFlow.from_client_config(
            self.credentials, self.option["scopes"]
        )
        creds = flow.run_local_server(port=0)
        with self._lock:
            self._creds = creds
            self.token = json.loads(creds.to_json())
        self._autosave()

    def _autosave(self):
        """
        ## 更新時の自動保存

        `saveToken` が `True` の場合だけ `save` を呼ぶ。
        保存に失敗しても処理は続ける。

        | 戻り値 | 説明 |
        |---|---|
        | `None` | なし |
        """
        if self.saveToken:
            try:
                self.save()
            except OSError:
                logging.exception("保存に失敗しました")

    def save(self):
        """
        ## ファイル出力

        現在のトークンと認証情報を、所有者だけが読める権限で保存する。

        | 戻り値 | 条件 |
        |---|---|
        | `True` | 保存した |
        | `False` | 未認証のため保存していない(既存ファイルは残る) |
        """
        with self._lock:
            if self.token is None:
                return False
            for path, data in (
                (self.option["credentials_file"], self.credentials),
                (self.option["token_file"], self.token),
            ):
                if data is None:
                    continue
                temp = path.with_suffix(".tmp")
                fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                os.replace(temp, path)  # 書き込み途中の破損を防ぐ
        return True

    def update(self):
        """
        ## トークンの更新

        | 戻り値 | 説明 |
        |---|---|
        | `None` | `self.token` を更新する(`saveToken` が `True` なら保存) |
        """
        with self._lock:
            if self._creds is None:
                return
            self._creds.refresh(Request())
            self.token = json.loads(self._creds.to_json())
        self._autosave()  # save もロックを使うため、ロックの外で呼ぶ

    def _loop(self):
        """
        ## 自動更新スレッド

        `updateTime` 秒ごとに `update` を呼ぶ。

        | 戻り値 | 説明 |
        |---|---|
        | `None` | `with` を抜けると終了する |
        """
        while not self._stop.wait(self.updateTime):
            try:
                self.update()
            except Exception:
                logging.exception("トークンの更新に失敗しました")

    def get(self):
        """
        ## トークンの取得

        | 戻り値 | 説明 |
        |---|---|
        | `Credentials` | API ライブラリ用の認証オブジェクト |
        | `None` | 未認証 |
        """
        with self._lock:
            return self._creds

    def __enter__(self):
        """
        ## `with` の開始

        | 戻り値 | 説明 |
        |---|---|
        | `self` | このインスタンス |
        """
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """
        ## `with` の終了

        自動更新を止める。`saveToken` が `False` ならトークンを
        Google 側で無効化する。最後にメモリから破棄する。

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `exc_type` | `type \\| None` | 例外の型 |
        | `exc_value` | `BaseException \\| None` | 例外の内容 |
        | `traceback` | `TracebackType \\| None` | 発生箇所 |

        | 戻り値 | 説明 |
        |---|---|
        | `False` | 例外は呼び出し元へそのまま伝える |
        """
        self._stop.set()
        self._thread.join()
        try:
            if not self.saveToken and self._creds is not None:
                self._revoke()
        except Exception:
            logging.exception("終了処理に失敗しました")
        finally:
            self.token = self.credentials = self._creds = None
        return False

    def _revoke(self):
        """
        ## トークンの無効化

        | 戻り値 | 説明 |
        |---|---|
        | `None` | 失敗した場合は警告を出す |
        """
        token = self._creds.refresh_token or self._creds.token
        response = Request()(
            url=self.REVOKE_URL,
            method="POST",
            body=urlencode({"token": token}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=10,
        )
        if response.status != 200:
            logging.warning("無効化に失敗しました: %s", response.status)

