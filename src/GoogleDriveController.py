"""
# Google ドライブの操作

## パスの指定方法

| 書き方 | 意味 |
|---|---|
| `backup/2026/a.csv` | マイドライブからの階層 |
| `/` | マイドライブ直下 |
| `id:フォルダID` | ID で直接指定する |
| `id:フォルダID/a.csv` | ID のフォルダからの階層 |

共有されただけのフォルダはマイドライブの階層に無いため、`id:` で指定する。
同じ階層に同じ名前が複数ある場合は、誤操作を防ぐためエラーにする。
"""

import io
import mimetypes
import os
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload, MediaIoBaseUpload

from GoogleTokenController import GoogleTOKENControl

# ## 定数
#
# | 定数名 | 値 | 説明 |
# |---|---|---|
# | `FOLDER_TYPE` | `application/vnd.google-apps.folder` | フォルダの MIME タイプ |
# | `GOOGLE_APPS` | `application/vnd.google-apps.` | ドキュメント等の MIME タイプの先頭 |
# | `FIELDS` | `str` | 取得するファイル情報の項目 |
FOLDER_TYPE = "application/vnd.google-apps.folder"
GOOGLE_APPS = "application/vnd.google-apps."
FIELDS = "id, name, mimeType, size, modifiedTime"


class GoogleDrive(GoogleTOKENControl):
    """
    ## Google ドライブのファイル操作

    `GoogleTOKENControl` を継承する。

    ### メンバ

    | メンバ | 型 | 説明 |
    |---|---|---|
    | `driveFile` | `str \\| None` | `with` で開くファイルのパス |
    | `_file` | `dict \\| None` | 開いているファイルの情報。`None` は未オープン |
    | `_service` | `Resource \\| None` | Drive API の接続 |
    """

    def __init__(self, driveFile=None, updateTime=3000, saveToken=True):
        """
        ## 初期化

        保存済みトークンが使えない場合は、ブラウザで認証する。

        | 引数 | 型 | 初期値 | 説明 |
        |---|---|---|---|
        | `driveFile` | `str \\| None` | `None` | `read` / `write` の対象 |
        | `updateTime` | `int` | `3000` | トークンの更新間隔[秒] |
        | `saveToken` | `bool` | `True` | トークンをファイルに保存するか |
        """
        super().__init__(updateTime, "GOOGLE_DRIVE_OPTION", saveToken)
        self.driveFile = driveFile
        self._file = None
        self._service = None
        if self.token is None:
            try:
                self.login()
            except BaseException:
                super().__exit__(None, None, None)
                raise

    def __enter__(self):
        """
        ## `with` の開始

        `driveFile` が指定されていれば開く。

        | 戻り値 | 説明 |
        |---|---|
        | `GoogleDrive` | このインスタンス |
        """
        if self.driveFile is not None:
            try:
                self.open(self.driveFile)
            except BaseException:
                super().__exit__(None, None, None)
                raise
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """
        ## `with` の終了

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `exc_type` | `type \\| None` | 例外の型 |
        | `exc_value` | `BaseException \\| None` | 例外の内容 |
        | `traceback` | `TracebackType \\| None` | 発生箇所 |

        | 戻り値 | 説明 |
        |---|---|
        | `False` | 例外は呼び出し元へそのまま伝える |
        """
        self.close()
        self._service = None
        return super().__exit__(exc_type, exc_value, traceback)

    # ## 内部処理

    def _files(self):
        """
        ## Drive API の `files` リソース

        | 戻り値 | 説明 |
        |---|---|
        | `Resource` | `files()` の呼び出し元 |
        """
        if self._service is None:
            if self.get() is None:
                raise RuntimeError("未認証です")
            self._service = build("drive", "v3", credentials=self.get())
        return self._service.files()

    def _info(self, file_id):
        """
        ## ID からファイル情報を取得

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `file_id` | `str` | ファイル ID |

        | 戻り値 | 説明 |
        |---|---|
        | `dict` | `FIELDS` の項目 |
        """
        return self._files().get(
            fileId=file_id, fields=FIELDS, supportsAllDrives=True
        ).execute()

    def _children(self, folder_id, name=None):
        """
        ## フォルダ内の一覧

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `folder_id` | `str` | フォルダ ID |
        | `name` | `str \\| None` | 指定すると同じ名前だけを返す |

        | 戻り値 | 説明 |
        |---|---|
        | `list[dict]` | ゴミ箱を除くファイル情報 |
        """
        query = f"'{folder_id}' in parents and trashed = false"
        if name is not None:
            escaped = name.replace("\\", "\\\\").replace("'", "\\'")
            query += f" and name = '{escaped}'"
        items, page = [], None
        while True:
            response = self._files().list(
                q=query,
                fields=f"nextPageToken, files({FIELDS})",
                pageSize=1000,
                pageToken=page,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            ).execute()
            items += response.get("files", [])
            page = response.get("nextPageToken")
            if page is None:
                return items

    def _find(self, path):
        """
        ## パスからファイル情報を検索

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `path` | `str` | ドライブのパス |

        | 戻り値 | 条件 |
        |---|---|
        | `dict` | 見つかった |
        | `None` | 存在しない |

        | 例外 | 条件 |
        |---|---|
        | `ValueError` | パスが空、または同じ名前が複数ある |
        """
        if not path:
            raise ValueError("パスが空です")
        parts = [p for p in path.split("/") if p]
        if parts and parts[0].startswith("id:"):
            item = self._info(parts.pop(0)[3:])
        else:
            item = self._info("root")
        for part in parts:
            if item["mimeType"] != FOLDER_TYPE:
                return None
            found = self._children(item["id"], part)
            if len(found) > 1:
                raise ValueError(f"同じ名前が複数あります: {path} ({part})")
            if not found:
                return None
            item = found[0]
        return item

    def _require(self, path):
        """
        ## 存在するファイル情報の取得

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `path` | `str` | ドライブのパス |

        | 戻り値 | 説明 |
        |---|---|
        | `dict` | ファイル情報 |

        | 例外 | 条件 |
        |---|---|
        | `FileNotFoundError` | 存在しない |
        """
        item = self._find(path)
        if item is None:
            raise FileNotFoundError(f"ドライブにありません: {path}")
        return item

    def _new_target(self, path):
        """
        ## 作成先の情報

        この時点ではフォルダもファイルも作らない。

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `path` | `str` | 作成するファイルのパス |

        | 戻り値 | 説明 |
        |---|---|
        | `dict` | `id` が `None` で、`name` と `parent_path` を持つ情報 |

        | 例外 | 条件 |
        |---|---|
        | `ValueError` | ファイル名が無い |
        """
        parent, _, name = path.rpartition("/")
        if not name or name.startswith("id:"):
            raise ValueError(f"ファイル名がありません: {path}")
        return {
            "id": None, "name": name, "parent_path": parent or "/", "mimeType": None
        }

    @staticmethod
    def _check_binary(item):
        """
        ## 読み書きできるファイルかの確認

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `item` | `dict` | ファイル情報 |

        | 戻り値 | 説明 |
        |---|---|
        | `None` | 問題なし |

        | 例外 | 条件 |
        |---|---|
        | `ValueError` | フォルダ、Google ドキュメント等 |
        """
        if (item["mimeType"] or "").startswith(GOOGLE_APPS):
            raise ValueError(
                f"フォルダや Google ドキュメント等は扱えません: {item['name']}"
            )

    def _send(self, item, media):
        """
        ## 内容の送信(新規作成または上書き)

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `item` | `dict` | 送信先。`id` が `None` なら新規作成 |
        | `media` | `MediaUpload` | 送信する内容 |

        | 戻り値 | 説明 |
        |---|---|
        | `dict` | 送信後のファイル情報 |
        """
        if item["id"] is None:
            parent = item.get("parent") or self.mkdir(item["parent_path"])
            request = self._files().create(
                body={"name": item["name"], "parents": [parent]},
                media_body=media,
                fields=FIELDS,
                supportsAllDrives=True,
            )
        else:
            request = self._files().update(
                fileId=item["id"],
                media_body=media,
                fields=FIELDS,
                supportsAllDrives=True,
            )
        return request.execute()

    # ## フォルダの作成

    def mkdir(self, path):
        """
        ## フォルダの作成(`mkdir -p` 相当)

        途中のフォルダも含めて、無いものだけを作る。

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `path` | `str` | ドライブのフォルダのパス |

        | 戻り値 | 説明 |
        |---|---|
        | `str` | 指定したフォルダの ID |

        | 例外 | 条件 |
        |---|---|
        | `NotADirectoryError` | 途中または末尾がファイル |
        | `ValueError` | パスが空、または同じ名前が複数ある |
        """
        if not path:
            raise ValueError("パスが空です")
        parts = [p for p in path.split("/") if p]
        if parts and parts[0].startswith("id:"):
            item = self._info(parts.pop(0)[3:])
        else:
            item = self._info("root")
        for part in parts:
            if item["mimeType"] != FOLDER_TYPE:
                raise NotADirectoryError(f"フォルダではありません: {item['name']}")
            found = self._children(item["id"], part)
            if len(found) > 1:
                raise ValueError(f"同じ名前が複数あります: {path} ({part})")
            if found:
                item = found[0]
            else:
                item = self._files().create(
                    body={
                        "name": part,
                        "mimeType": FOLDER_TYPE,
                        "parents": [item["id"]],
                    },
                    fields=FIELDS,
                    supportsAllDrives=True,
                ).execute()
        if item["mimeType"] != FOLDER_TYPE:
            raise NotADirectoryError(f"フォルダではありません: {path}")
        return item["id"]

    # ## `driveFile` の操作

    def open(self, driveFile):
        """
        ## ファイルを開く

        ファイルが無くても開ける(`write` でフォルダとファイルを作成する)。

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `driveFile` | `str` | ドライブのパス |

        | 戻り値 | 説明 |
        |---|---|
        | `None` | なし |
        """
        item = self._find(driveFile) or self._new_target(driveFile)
        if item["id"] is not None:
            self._check_binary(item)
        self.driveFile = driveFile
        self._file = item

    def close(self):
        """
        ## ファイルを閉じる

        `write` はその場で送信するため、ここでは情報を破棄するだけ。

        | 戻り値 | 説明 |
        |---|---|
        | `None` | なし |
        """
        self._file = None

    def read(self, encoding="UTF-8"):
        """
        ## 読み込み

        | 引数 | 型 | 初期値 | 説明 |
        |---|---|---|---|
        | `encoding` | `str` | `"UTF-8"` | 文字コード。`"bin"` はバイナリ |

        | 戻り値 | 条件 |
        |---|---|
        | `str` | 文字コードを指定した |
        | `bytes` | `encoding="bin"` |
        """
        if self._file is None:
            raise RuntimeError("ファイルを開いていません")
        if self._file["id"] is None:
            raise FileNotFoundError(f"ドライブにありません: {self.driveFile}")
        data = self._files().get_media(
            fileId=self._file["id"], supportsAllDrives=True
        ).execute()
        return data if encoding == "bin" else data.decode(encoding)

    def write(self, data, mode="w", encoding="UTF-8"):
        """
        ## 書き込み

        追記は、現在の内容を読み込んでから全体を上書きする。

        | 引数 | 型 | 初期値 | 説明 |
        |---|---|---|---|
        | `data` | `str \\| bytes` | なし | 書き込む内容(`"bin"` は `bytes`) |
        | `mode` | `str` | `"w"` | `"w"` 上書き / `"a"` 追記 |
        | `encoding` | `str` | `"UTF-8"` | 文字コード。`"bin"` はバイナリ |

        | 戻り値 | 説明 |
        |---|---|
        | `None` | なし |
        """
        if mode not in ("w", "a"):
            raise ValueError(f"mode は 'w' か 'a' です: {mode}")
        if self._file is None:
            raise RuntimeError("ファイルを開いていません")
        if mode == "a" and self._file["id"] is not None:
            data = self.read(encoding) + data
        raw = bytes(data) if encoding == "bin" else data.encode(encoding)
        mime = mimetypes.guess_type(self._file["name"])[0] or "application/octet-stream"
        media = MediaIoBaseUpload(io.BytesIO(raw), mimetype=mime)
        self._file = self._send(self._file, media)

    # ## `driveFile` を指定しなくても使える操作

    def upload(self, src, dist):
        """
        ## アップロード

        同じ名前のファイルがある場合は上書きする。無いフォルダは作成する。
        `dist` が存在しない場合、末尾が `/` ならフォルダ、それ以外はファイル名とする。

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `src` | `str \\| Path` | パソコン側のファイル |
        | `dist` | `str` | ドライブのフォルダ、またはファイルのパス |

        | 戻り値 | 説明 |
        |---|---|
        | `str` | アップロードしたファイルの ID |
        """
        src = Path(src)
        if not src.is_file():
            raise FileNotFoundError(f"ファイルがありません: {src}")
        item = self._find(dist)
        if item is not None and item["mimeType"] == FOLDER_TYPE:
            found = self._children(item["id"], src.name)
            if len(found) > 1:
                raise ValueError(f"同じ名前が複数あります: {src.name}")
            item = found[0] if found else {
                "id": None, "name": src.name, "parent": item["id"], "mimeType": None
            }
        elif item is None:
            if dist.endswith("/"):
                item = {
                    "id": None, "name": src.name, "parent_path": dist, "mimeType": None
                }
            else:
                item = self._new_target(dist)
        elif dist.endswith("/"):
            raise NotADirectoryError(f"フォルダではありません: {dist}")
        if item["id"] is not None:
            self._check_binary(item)
        media = MediaFileUpload(
            str(src),
            mimetype=mimetypes.guess_type(src.name)[0] or "application/octet-stream",
            resumable=src.stat().st_size > 0,  # 空ファイルは分割送信できない
        )
        try:
            return self._send(item, media)["id"]
        finally:
            media.stream().close()  # 閉じないと Windows で元ファイルを削除できない

    def download(self, src, dist):
        """
        ## ダウンロード

        | 引数 | 型 | 説明 |
        |---|---|---|
        | `src` | `str` | ドライブのファイルのパス |
        | `dist` | `str \\| Path` | パソコン側のフォルダ、またはファイルのパス |

        | 戻り値 | 説明 |
        |---|---|
        | `Path` | 保存先 |
        """
        item = self._require(src)
        self._check_binary(item)
        path = Path(dist)
        if path.is_dir():
            name = Path(item["name"]).name
            if name in ("", ".."):
                raise ValueError(f"保存できないファイル名です: {item['name']}")
            path = path / name
        temp = path.with_name(path.name + ".part")
        try:
            with temp.open("wb") as f:
                if int(item.get("size", 0)) > 0:
                    request = self._files().get_media(
                        fileId=item["id"], supportsAllDrives=True
                    )
                    downloader = MediaIoBaseDownload(f, request)
                    done = False
                    while not done:
                        _, done = downloader.next_chunk()
            os.replace(temp, path)  # 失敗時に壊れたファイルを残さない
        finally:
            temp.unlink(missing_ok=True)
        return path

    def ls(self, target="/"):
        """
        ## 一覧の表示

        | 引数 | 型 | 初期値 | 説明 |
        |---|---|---|---|
        | `target` | `str` | `"/"` | ドライブのフォルダのパス |

        | 戻り値 | 説明 |
        |---|---|
        | `list[dict]` | ファイル情報(フォルダが先、名前順) |

        ### 戻り値の dict のキー

        | キー | 型 | 説明 |
        |---|---|---|
        | `id` | `str` | ファイル ID |
        | `name` | `str` | 名前 |
        | `mimeType` | `str` | 種類 |
        | `size` | `str` | バイト数(フォルダ等には無い) |
        | `modifiedTime` | `str` | 更新日時 |
        """
        folder = self._require(target)
        if folder["mimeType"] != FOLDER_TYPE:
            raise NotADirectoryError(f"フォルダではありません: {target}")
        items = sorted(
            self._children(folder["id"]),
            key=lambda i: (i["mimeType"] != FOLDER_TYPE, i["name"]),
        )
        for item in items:
            print(item["name"] + ("/" if item["mimeType"] == FOLDER_TYPE else ""))
        return items

    def delete(self, target, keep=(), permanent=False):
        """
        ## 削除

        | `target` の種類 | 削除するもの |
        |---|---|
        | フォルダ | 中身すべて(フォルダ自体は残る) |
        | ファイル | そのファイル |

        | 引数 | 型 | 初期値 | 説明 |
        |---|---|---|---|
        | `target` | `str` | なし | ドライブのパス |
        | `keep` | `Iterable[str]` | `()` | 削除しないファイルの ID |
        | `permanent` | `bool` | `False` | `True` は完全削除、`False` はゴミ箱へ移動 |

        | 戻り値 | 説明 |
        |---|---|
        | `list[str]` | 削除した名前 |

        | 例外 | 条件 |
        |---|---|
        | `ValueError` | ルートフォルダ(`/`)を指定した |
        """
        item = self._require(target)
        if item["id"] == self._info("root")["id"]:
            raise ValueError("ルートフォルダ(/)は指定できません")
        if item["mimeType"] == FOLDER_TYPE:
            items = self._children(item["id"])
        else:
            items = [item]
        keep = set(keep)
        deleted = []
        for child in items:
            if child["id"] in keep:
                continue
            if permanent:
                request = self._files().delete(
                    fileId=child["id"], supportsAllDrives=True
                )
            else:
                request = self._files().update(
                    fileId=child["id"], body={"trashed": True}, supportsAllDrives=True
                )
            request.execute()
            deleted.append(child["name"])
        return deleted
