from enum import Enum


class AudioFormat(str, Enum):
    WAV = 'wav'
    MP3 = 'mp3'
    WEBM = 'webm'
    OGG = 'ogg'
    M4A = 'm4a'
    AAC = 'aac'
    FLAC = 'flac'
    OPUS = 'opus'
    MP4 = 'mp4'
    AMR = 'amr'
    AVI = 'avi'
    AIFF = 'aiff'
    FLV = 'flv'
    MKV = 'mkv'
    MPEG = 'mpeg'
    WMA = 'wma'
    WMV = 'wmv'


MIME_TYPE_MAP: dict[str, str] = {
    AudioFormat.WAV: 'audio/wav',
    AudioFormat.MP3: 'audio/mpeg',
    AudioFormat.WEBM: 'audio/webm',
    AudioFormat.OGG: 'audio/ogg',
    AudioFormat.M4A: 'audio/mp4',
    AudioFormat.AAC: 'audio/aac',
    AudioFormat.FLAC: 'audio/flac',
    AudioFormat.OPUS: 'audio/opus',
    AudioFormat.MP4: 'audio/mp4',
    AudioFormat.AMR: 'audio/amr',
    AudioFormat.AVI: 'video/avi',
    AudioFormat.AIFF: 'audio/aiff',
    AudioFormat.FLV: 'video/flv',
    AudioFormat.MKV: 'video/x-matroska',
    AudioFormat.MPEG: 'audio/mpeg',
    AudioFormat.WMA: 'audio/x-ms-wma',
    AudioFormat.WMV: 'video/x-ms-wmv',
}


def get_mime_type(ext: str) -> str:
    ext_lower = ext.lower().lstrip('.')
    return MIME_TYPE_MAP.get(ext_lower, f'audio/{ext_lower}')
