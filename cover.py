"""给音乐文件补专辑封面: 检查是否已有内嵌封面, 没有就从匹配到的歌曲下载并写入文件"""

import base64

import httpx
import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.aiff import AIFF
from mutagen.id3 import APIC, ID3
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE



def has_cover(path):
    """音乐文件是否已经有内嵌封面"""
    audio = mutagen.File(path)
    if audio is None:
        return False
    if isinstance(audio, FLAC):
        return bool(audio.pictures)
    if isinstance(audio, MP4):
        return bool(audio.tags and audio.tags.get("covr"))
    tags = getattr(audio, "tags", None)
    if tags is None:
        return False
    if hasattr(tags, "getall"):  # ID3 (mp3 等)
        return bool(tags.getall("APIC"))
    return bool(tags.get("metadata_block_picture"))  # Vorbis/Opus


def _image_mime(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def download_image(url):
    """下载封面, 不是有效图片则返回 None"""
    try:
        response = httpx.get(url, timeout=20, follow_redirects=True)
        response.raise_for_status()
    except httpx.HTTPError as e:
        print(f"  下载封面失败: {type(e).__name__}: {e}")
        return None
    data = response.content
    # QQ音乐对不存在的封面会返回一张很小的默认图
    if len(data) < 2048 or _image_mime(data) is None:
        print(f"  封面无效: {url}")
        return None
    return data


def embed_cover(path, data):
    """把封面写入音乐文件, 不支持的格式返回 False"""
    picture = Picture()
    picture.type = 3  # front cover
    picture.mime = mime = _image_mime(data)
    picture.desc = "Cover"
    picture.data = data
    audio = mutagen.File(path)
    if isinstance(audio, FLAC):
        audio.add_picture(picture)
        audio.save()
        return True
    if isinstance(audio, (OggVorbis, OggOpus)):
        # Ogg 用 base64 编码的 FLAC Picture 块存封面
        audio["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii")]
        audio.save()
        return True
    if isinstance(audio, MP4):
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        audio.tags["covr"] = [MP4Cover(data, imageformat=fmt)]
        audio.save()
        return True
    if audio is not None and (isinstance(audio.tags, ID3) or (audio.tags is None and isinstance(audio, (MP3, AIFF, WAVE)))):
        if audio.tags is None:
            audio.add_tags()
        audio.tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
        audio.save()
        return True
    print(f"  不支持写入封面的格式: {path}")
    return False


def ensure_cover(path, song_name, matched_song=None, sources=None, duration_s=None):
    """文件没有封面时补上: 优先用已匹配的歌曲, 否则按 sources 依次搜索可靠匹配

    返回 True 表示文件现在有封面
    """
    from run import SOURCES, get_audio_duration, search_song  # 复用歌词的匹配规则

    if has_cover(path):
        return True
    if duration_s is None:
        duration_s = get_audio_duration(path)

    def candidates():
        if matched_song is not None and matched_song.cover_url:
            yield matched_song
        for source in sources or SOURCES:
            if matched_song is not None and source == matched_song.source:
                continue
            try:
                song = search_song(source, song_name, duration_s)
            except Exception as e:
                print(f"  [{source.name}] 搜索失败: {type(e).__name__}: {e}")
                continue
            if song is not None and song.cover_url:
                yield song

    for song in candidates():
        data = download_image(song.cover_url)
        if data and embed_cover(path, data):
            print(f"  已写入封面 [{song.source.name}] {song.title} - {song.artist}")
            return True
    print("  没有找到可靠的封面")
    return False
