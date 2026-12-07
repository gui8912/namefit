# -*- coding: utf-8 -*-
"""MP3（ID3v2）与 FLAC（Vorbis Comment）标签读取，纯标准库。

只取改名要用的几项：标题、艺术家、专辑、曲目号、年份。
不做写入、不解析封面。读不到就返回空字典，调用方用原文件名兜底。
"""
import os
import struct

# ID3v2 里用到的帧 -> 内部键
_FRAME_MAP = {
    'TIT2': 'title', 'TPE1': 'artist', 'TALB': 'album',
    'TRCK': 'track', 'TYER': 'year', 'TDRC': 'year',
    'TPE2': 'album_artist', 'TCON': 'genre',
}

_MAX_FRAMES = 512


def _decode_id3_text(raw):
    """ID3 文本帧：第 1 字节是编码，后面是内容。"""
    if not raw:
        return ''
    enc = raw[0]
    body = raw[1:]
    try:
        if enc == 0:
            s = body.decode('latin-1', 'replace')
        elif enc == 1:
            s = body.decode('utf-16', 'replace')      # 带 BOM，用 utf-16 自动识别
        elif enc == 2:
            s = body.decode('utf-16-be', 'replace')
        elif enc == 3:
            s = body.decode('utf-8', 'replace')
        else:
            s = body.decode('latin-1', 'replace')
    except (UnicodeDecodeError, IndexError):
        return ''
    return s.replace('\x00', '').strip()


def _syncsafe(b):
    """ID3v2 标签头/帧长用的 7bit 编码：每字节只用低 7 位。"""
    if len(b) < 4:
        return 0
    return ((b[0] & 0x7F) << 21) | ((b[1] & 0x7F) << 14) | ((b[2] & 0x7F) << 7) | (b[3] & 0x7F)


def _valid_fid(fid):
    """ID3 帧 ID 是 4 个字符，只允许 A-Z 和 0-9（TIT2、TRCK 这类都带数字）。"""
    return len(fid) == 4 and all(0x41 <= c <= 0x5A or 0x30 <= c <= 0x39 for c in fid)


def _read_id3v2(f):
    head = f.read(10)
    if len(head) < 10 or head[:3] != b'ID3':
        return {}
    ver = head[3]
    flags = head[5]
    size = _syncsafe(head[6:10])
    if size <= 0 or size > 4 * 1024 * 1024:      # 防御超大/损坏标签
        return {}
    body = f.read(size)
    pos = 0
    # v2.3/v2.4 扩展头
    if flags & 0x40:
        if len(body) < 4:
            return {}
        ext = struct.unpack('>I', body[:4])[0] if ver == 3 else _syncsafe(body[:4])
        pos = 4 + ext
    out = {}
    for _ in range(_MAX_FRAMES):
        if pos + 10 > len(body):
            break
        fid = body[pos:pos + 4]
        if not _valid_fid(fid):
            break
        raw_size = body[pos + 4:pos + 8]
        fsize = _syncsafe(raw_size) if ver == 4 else struct.unpack('>I', raw_size)[0]
        if fsize <= 0 or pos + 10 + fsize > len(body):
            break
        payload = body[pos + 10:pos + 10 + fsize]
        key = _FRAME_MAP.get(fid.decode('latin-1', 'replace'))
        if key and key not in out:
            val = _decode_id3_text(payload)
            if val:
                out[key] = val
        pos += 10 + fsize
    return out


def _read_flac(f):
    head = f.read(4)
    if head != b'fLaC':
        return {}
    out = {}
    for _ in range(64):
        bh = f.read(4)
        if len(bh) < 4:
            break
        last = bool(bh[0] & 0x80)
        btype = bh[0] & 0x7F
        blen = int.from_bytes(bh[1:4], 'big')
        if blen < 0 or blen > 8 * 1024 * 1024:
            break
        if btype == 4:                       # VORBIS_COMMENT
            data = f.read(blen)
            out.update(_parse_vorbis(data))
            break
        f.seek(blen, 1)
        if last:
            break
    return out


def _parse_vorbis(data):
    """Vorbis Comment：厂商长度+串，然后 条目数，每条「KEY=值」。"""
    out = {}
    keymap = {'TITLE': 'title', 'ARTIST': 'artist', 'ALBUM': 'album',
              'TRACKNUMBER': 'track', 'DATE': 'year'}
    try:
        pos = 0
        vlen = struct.unpack('<I', data[pos:pos + 4])[0]
        pos += 4 + vlen
        count = struct.unpack('<I', data[pos:pos + 4])[0]
        pos += 4
        if count > 4096:
            return out
        for _ in range(count):
            ln = struct.unpack('<I', data[pos:pos + 4])[0]
            pos += 4
            raw = data[pos:pos + ln]
            pos += ln
            if b'=' not in raw:
                continue
            k, v = raw.split(b'=', 1)
            key = keymap.get(k.decode('ascii', 'replace').upper())
            if key and key not in out:
                val = v.decode('utf-8', 'replace').strip()
                if val:
                    out[key] = val
    except (struct.error, IndexError):
        pass
    return out


def read_meta(path):
    """
    读音乐标签。返回 dict，可能含 title / artist / album / track / year。
    读不到返回 {}，任何异常都吞掉（损坏文件不能让整次扫描崩）。
    """
    try:
        if not os.path.isfile(path):
            return {}
        with open(path, 'rb') as f:
            head = f.read(4)
            f.seek(0)
            if head == b'fLaC':
                return _read_flac(f)
            if head[:3] == b'ID3':
                return _read_id3v2(f)
            # 无 ID3v2 头的 MP3 只能靠文件名，不算错
            return {}
    except (OSError, struct.error, ValueError, IndexError):
        return {}


def track_no(s):
    """把 '3/12' 取成 '3'；纯数字原样；其它返回空。"""
    s = str(s or '').strip()
    if not s:
        return ''
    head = s.split('/')[0].strip()
    return head if head.isdigit() else ''
