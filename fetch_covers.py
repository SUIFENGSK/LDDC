"""给已有的音乐文件补专辑封面

用法:
    python fetch_covers.py /volume1/music              # 检查整个目录, 补上缺失的封面
    python fetch_covers.py /volume1/music --dry-run    # 只列出缺封面的文件
    python fetch_covers.py "a - b.flac" "c - d.mp3"    # 只处理指定文件

文件名需为 "歌手 - 歌名.扩展名", 匹配规则与下载歌词相同(歌名/歌手一致且时长相差不超过 3 秒)
"""

import argparse
import os
import sys
import time
import unicodedata

from cover import ensure_cover, has_cover

AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".ogg", ".opus", ".aiff", ".wav", ".wma", ".ape", ".dsf"}


def iter_audio_files(paths):
    for path in paths:
        if os.path.isdir(path):
            for name in sorted(os.listdir(path)):
                full = os.path.join(path, name)
                if os.path.isfile(full) and os.path.splitext(name)[1].lower() in AUDIO_EXTS:
                    yield full
        elif os.path.isfile(path):
            yield path
        else:
            print(f"找不到: {path}")


def main():
    parser = argparse.ArgumentParser(description="Embed missing album covers into music files.")
    parser.add_argument("paths", nargs="+", help="Music files or directories")
    parser.add_argument("--dry-run", action="store_true", help="Only list files without a cover")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds to wait between songs (default: 1)")
    args = parser.parse_args()

    missing, fixed, failed = 0, 0, []
    for path in iter_audio_files(args.paths):
        try:
            if has_cover(path):
                continue
        except Exception as e:
            print(f"无法读取: {path} ({type(e).__name__}: {e})")
            continue
        missing += 1
        song_name = unicodedata.normalize("NFC", os.path.splitext(os.path.basename(path))[0])
        print(f"缺封面: {song_name}")
        if args.dry_run:
            continue
        try:
            ok = ensure_cover(path, song_name)
        except Exception as e:
            print(f"  失败: {type(e).__name__}: {e}")
            ok = False
        if ok:
            fixed += 1
        else:
            failed.append(song_name)
        time.sleep(args.delay)

    print(f"\n缺封面 {missing} 首" + ("" if args.dry_run else f", 已补 {fixed} 首, 未找到 {len(failed)} 首"))
    for name in failed:
        print(f"  未找到: {name}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
