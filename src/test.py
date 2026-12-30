"""
# CSV を Google ドライブへ入れ替える

## 処理の流れ

| 順番 | 処理 |
|---|---|
| 1 | ローカルフォルダの CSV を探す(0件なら何も変更せず終了) |
| 2 | ドライブのフォルダへアップロードする(同じ名前は上書き) |
| 3 | 今回アップロードしていないドライブ上のファイルをゴミ箱へ移動する |
| 4 | アップロードしたローカルファイルをゴミ箱へ移動する |

## インストール

```
pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib send2trash
```
"""

from pathlib import Path

import send2trash

from GoogleDriveController import GoogleDrive

# ## 定数
#
# | 定数名 | 型 | 説明 |
# |---|---|---|
# | `LOCAL_FOLDER` | `Path` | アップロード元のフォルダ |
# | `DRIVE_FOLDER` | `str` | アップロード先(パス、または `id:フォルダID`) |
LOCAL_FOLDER = Path(r"C:\Users\kuma\Downloads\test")
DRIVE_FOLDER = "id:1gakGiYh_x6G34k_D9CgvBtKTl01B2Nt2"


def main():
    """
    ## CSV の入れ替え

    | 戻り値 | 説明 |
    |---|---|
    | `None` | なし |
    """
    files = sorted(LOCAL_FOLDER.glob("*.csv"))
    if not files:
        print(f"CSV がありません: {LOCAL_FOLDER}")
        return

    with GoogleDrive() as drive:
        uploaded = []
        for path in files:
            uploaded.append(drive.upload(path, DRIVE_FOLDER))
            print(f"{path.name} をアップロードしました")

        for name in drive.delete(DRIVE_FOLDER, keep=uploaded):
            print(f"{name} をゴミ箱へ移動しました")

    for path in files:
        send2trash.send2trash(str(path))


if __name__ == "__main__":
    main()