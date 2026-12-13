from LDDC.core.api.lyrics import search, get_lyrics
from LDDC.common.models import Source, SearchType
import os
import re
import sys
import unicodedata
import argparse

# 依次尝试的歌词源: QQ音乐 -> 网易云 -> 酷狗 -> LRCLIB
SOURCES = (Source.QM, Source.NE, Source.KG, Source.LRCLIB)


def save_lrc(filename, lrc_text, save_path="."):
    filename = "".join(c for c in filename if c not in r'\/:*?"<>|')
    filepath = os.path.join(save_path, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(lrc_text)
    print(f"已保存: {filepath}")


def convert_to_lrc(lyric):
    lrc_text = ""
    for line in lyric['orig']:
        words = line.words
        if words:
            start_time = line.start
            text = "".join([word.text for word in words])
            minutes = start_time // 60000
            seconds = (start_time % 60000) // 1000
            milliseconds = start_time % 1000
            lrc_line = f"[{minutes:02d}:{seconds:02d}.{milliseconds:03d}]{text}\n"
            lrc_text += lrc_line
    return lrc_text


# 这些版本一般不是想要的歌词(伴奏没有歌词, 翻唱/DJ版时间轴不同), 除非文件名里本身就有
UNWANTED_TAGS = ("伴奏", "伴唱", "纯音乐", "instrumental", "karaoke", "inst.", "off vocal", "dj", "翻自", "cover", "remix", "live", "demo", "片段", "铃声")


def _norm(text):
    # NFKC: macOS/SMB 上的文件名是分解形式(NFD), 韩文/日文要先合成才能和搜索结果比较
    return "".join(c for c in unicodedata.normalize("NFKC", str(text)).lower() if c.isalnum())


_BRACKETS = re.compile(r"[\(（\[【]([^\)）\]】]*)[\)）\]】]")


def _variants(text):
    """名字的几种写法: 'BIGBANG (빅뱅)' -> {'bigbang빅뱅', 'bigbang', '빅뱅'}"""
    variants = {_norm(text), _norm(_BRACKETS.sub("", text))}
    variants.update(_norm(inner) for inner in _BRACKETS.findall(text))
    return {v for v in variants if v}


# 歌曲时长与音乐文件相差超过这么多秒就视为不同版本
DURATION_TOLERANCE_S = 3


def get_audio_duration(path):
    """读取音乐文件时长(秒), 读不到返回 None"""
    try:
        import mutagen

        audio = mutagen.File(path)
        if audio is not None and audio.info and audio.info.length:
            return float(audio.info.length)
    except Exception as e:
        print(f"读取时长失败: {type(e).__name__}: {e}")
    return None


def search_keywords(song_name):
    """搜索关键词: 先用完整文件名, 找不到再用去掉括号注释的简化版"""
    song_name = unicodedata.normalize("NFC", song_name)
    keywords = [song_name.replace(" _ ", " ")]
    if " - " in song_name:
        artist_part, title = song_name.split(" - ", 1)
        artists = [_BRACKETS.sub("", a).strip() for a in re.split(r"\s*_\s*", artist_part)]
        simple = " ".join([*(a for a in artists if a), _BRACKETS.sub("", title).strip()])
    else:
        simple = _BRACKETS.sub("", song_name).strip()
    if simple and simple != keywords[0]:
        keywords.append(simple)
    return keywords


def search_song(source, song_name, duration_s=None):
    """在一个歌词源里搜索可靠匹配, 依次尝试 search_keywords 的关键词"""
    for keyword in search_keywords(song_name):
        result = search(source, keyword, SearchType.SONG)
        song = pick_song(result, song_name, duration_s) if result else None
        if song is not None:
            return song
    return None


def pick_song(results, song_name, duration_s=None, limit=10):
    """从搜索结果里挑可靠匹配 "歌手 - 歌名" 的一首, 没有则返回 None

    可靠 = 歌名一致 + 歌手一致 + 不是伴奏/DJ/翻唱等版本 + (已知文件时长时)时长相差 <= DURATION_TOLERANCE_S
    """
    if " - " in song_name:
        artist_part, title = song_name.split(" - ", 1)
        # 文件名里多位歌手用 "_" 分隔(有时没有空格), 歌手名后面可能带括号里的别名
        artists = set().union(*(_variants(a) for a in re.split(r"\s*_\s*", artist_part)))
        artists |= _variants(artist_part)  # "S_H_E" 是 "S.H.E" 的文件名写法, 整体也算一个歌手
    else:
        artists, title = set(), song_name
    target_title = _norm(title)
    # 去掉括号注释后的歌名, 如 "심쿵해 (怦然心动)" -> "심쿵해", "Aim High (Explicit)" -> "Aim High"
    target_base = _norm(_BRACKETS.sub("", title)) or target_title
    lowered_name = song_name.lower()

    best, best_key = None, None
    for index, song in enumerate(list(results)[:limit]):
        song_title, song_artist = _norm(song.title), _norm(song.artist)
        song_base = _norm(_BRACKETS.sub("", song.title)) or song_title
        if not (song_title == target_title or (target_title and song_title.startswith(target_title)) or song_base == target_base):
            continue
        if artists and not any(a == song_artist or (len(a) >= 2 and a in song_artist) for a in artists):
            continue
        full_text = f"{song.title} {getattr(song, 'subtitle', '') or ''} {song.album or ''}".lower()
        if any(tag in full_text and tag not in lowered_name for tag in UNWANTED_TAGS):
            continue
        diff = None
        if duration_s is not None:
            if not song.duration:
                continue  # 无法校验时长, 宁缺毋滥
            diff = abs(song.duration / 1000 - duration_s)
            if diff > DURATION_TOLERANCE_S:
                print(f"  跳过 {song.title} - {song.artist}: 时长相差 {diff:.1f}s")
                continue
        # 时长越接近越好, 其次歌名完全一致, 再其次搜索排名
        key = (diff if diff is not None else 0, song_title != target_title, index)
        if best_key is None or key < best_key:
            best, best_key = song, key
    return best


def download_lyrics(song_name, save_path=".", output_name=None, audio_file=None):
    """下载歌词, 成功返回匹配到的歌曲, 否则返回 None"""
    duration_s = get_audio_duration(audio_file) if audio_file else None
    if audio_file and duration_s is None:
        print("警告: 无法读取音乐时长, 本次不做时长校验")
    for source in SOURCES:
        try:
            song = search_song(source, song_name, duration_s)
        except Exception as e:
            print(f"[{source.name}] 搜索失败: {type(e).__name__}: {e}")
            continue
        if song is None:
            print(f"[{source.name}] 没有可靠匹配")
            continue
        print(f"[{source.name}] {song.title} - {song.artist} ({song.duration / 1000:.0f}s, 文件 {duration_s:.0f}s)" if duration_s else f"[{source.name}] {song.title} - {song.artist}")
        try:
            lrc_text = convert_to_lrc(get_lyrics(song))
        except Exception as e:
            print(f"[{source.name}] 获取歌词失败: {type(e).__name__}: {e}")
            continue
        if not lrc_text:
            print(f"[{source.name}] 未找到歌词")
            continue
        save_lrc(f"{output_name or f'{song.artist} - {song.title}'}.lrc", lrc_text, save_path)
        return song
    print("所有歌词源均没有可靠匹配, 不保存歌词")
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download lyrics for a song.")
    parser.add_argument("song_name", type=str, nargs="?", default="周杰伦 稻香", help="Name of the song (default: 周杰伦 稻香)")
    parser.add_argument("--save_path", type=str, default="./lyrics_temp", help="Directory to save lyrics")
    parser.add_argument("--output_name", type=str, default=None, help="Base name of the .lrc file (default: '<artist> - <title>' from the search result)")
    parser.add_argument("--file", type=str, default=None, help="Music file; its duration must match the search result within %d s" % DURATION_TOLERANCE_S)
    args = parser.parse_args()

    os.makedirs(args.save_path, exist_ok=True)  # 确保保存路径存在
    matched = download_lyrics(args.song_name, args.save_path, args.output_name, args.file)
    if args.file:
        # 顺便检查封面, 没有就补上(失败不影响歌词结果)
        try:
            from cover import ensure_cover

            ensure_cover(args.file, args.song_name, matched)
        except Exception as e:
            print(f"补封面失败: {type(e).__name__}: {e}")
    sys.exit(0 if matched is not None else 1)
