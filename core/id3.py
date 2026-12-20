# -*- coding: utf-8 -*-
"""音乐标签读取：MP3（ID3v2）、FLAC（Vorbis Comment）、M4A/MP4（iTunes ilst）、
WMA/ASF（Content Description / Extended Content Description）、OGG（Vorbis/Opus）、
WAV（LIST/INFO 与 id3 块），纯标准库。

只取改名与标签修正要用的几项：标题、艺术家、专辑、专辑歌手、流派、曲目号、年份。
写回见 core/tagfix.py；这里只读，读不到返回空字典，调用方用原文件名兜底。
"""
import io
import os
import struct

# ID3v2 里用到的帧 -> 内部键
_FRAME_MAP = {
    'TIT2': 'title', 'TPE1': 'artist', 'TALB': 'album',
    'TRCK': 'track', 'TPOS': 'disc', 'TYER': 'year', 'TDRC': 'year',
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
            # 按规范是 ISO-8859-1，但大量老中文 MP3 实际把 GBK 塞在 0 号编码里；
            # 先按 GBK 试，能解出汉字就用它，否则按 latin-1 原样。
            s = None
            try:
                g = body.decode('gbk')
                if any('\u4e00' <= ch <= '\u9fff' for ch in g):
                    s = g
            except UnicodeDecodeError:
                s = None
            if s is None:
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
              'TRACKNUMBER': 'track', 'DISCNUMBER': 'disc', 'DATE': 'year',
              'ALBUMARTIST': 'album_artist', 'GENRE': 'genre'}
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


# ============================================================
# M4A / MP4：moov > udta > meta > ilst > (©nam 等) > data
# ============================================================

_MP4_TEXT_KEYS = {
    b'\xa9nam': 'title', b'\xa9ART': 'artist', b'\xa9alb': 'album',
    b'aART': 'album_artist', b'\xa9gen': 'genre', b'\xa9day': 'year',
}


def _mp4_iter_atoms(f, start, end):
    """按 4 字节大端长度逐个子块产出 (typ, payload_start, payload_end)；流式，不整读文件。"""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        hd = f.read(8)
        if len(hd) < 8:
            break
        size = struct.unpack('>I', hd[:4])[0]
        typ = hd[4:8]
        hdr = 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                break
            size = struct.unpack('>Q', ext)[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            break
        yield typ, pos + hdr, pos + size
        pos += size


def _read_mp4(f):
    """读 iTunes 风格标签。moov 在文件头或尾都可能，逐层只读小块。"""
    f.seek(0, os.SEEK_END)
    total = f.tell()
    out = {}
    moov = None
    for typ, ps, pe in _mp4_iter_atoms(f, 0, total):
        if typ == b'moov':
            moov = (ps, pe)
            break
    if not moov:
        return out
    udta = meta = ilst = None
    for typ, ps, pe in _mp4_iter_atoms(f, moov[0], moov[1]):
        if typ == b'udta':
            udta = (ps, pe)
            break
    if not udta:
        return out
    for typ, ps, pe in _mp4_iter_atoms(f, udta[0], udta[1]):
        if typ == b'meta':
            meta = (ps, pe)
            break
    if not meta:
        return out
    # meta 是 fullbox（4 字节 version/flags）再跟子块；个别 QuickTime 文件不带，两种都试
    for mstart in (meta[0] + 4, meta[0]):
        cand = None
        for typ, ps, pe in _mp4_iter_atoms(f, mstart, meta[1]):
            if typ == b'ilst':
                cand = (ps, pe)
                break
        if cand:
            ilst = cand
            break
    if not ilst:
        return out
    for typ, ps, pe in _mp4_iter_atoms(f, ilst[0], ilst[1]):
        if typ == b'disk':                      # 碟号是二进制（uint16 号 + uint16 总数），不是文本
            if 'disc' not in out:
                val = _mp4_disc_text(f, ps, pe)
                if val:
                    out['disc'] = val
            continue
        key = _MP4_TEXT_KEYS.get(typ)
        if not key or key in out:
            continue
        val = _mp4_item_text(f, ps, pe)
        if val:
            out[key] = val
    return out


def _mp4_disc_text(f, start, end):
    for typ, ps, pe in _mp4_iter_atoms(f, start, end):
        if typ != b'data' or pe - ps < 12:
            continue
        f.seek(ps + 8)                           # 跳过 type/flags + locale
        num, total = struct.unpack('>HH', f.read(4))
        if num <= 0:
            return ''
        return ('%d/%d' % (num, total)) if total else str(num)
    return ''


def _mp4_item_text(f, start, end):
    for typ, ps, pe in _mp4_iter_atoms(f, start, end):
        if typ != b'data' or pe - ps < 8:
            continue
        f.seek(ps)
        hd = f.read(8)
        dtype = struct.unpack('>I', hd[:4])[0] & 0xFFFFFF
        raw = f.read(pe - ps - 8)
        try:
            if dtype == 1:
                return raw.decode('utf-8', 'replace').strip('\x00').strip()
            if dtype == 2:
                return raw.decode('utf-16-be', 'replace').strip('\x00').strip()
        except UnicodeDecodeError:
            return ''
    return ''


# ============================================================
# WMA / ASF：Header Object > Content Description / Extended Content Description
# ============================================================

_ASF_HEADER = b'\x30\x26\xb2\x75\x8e\x66\xcf\x11\xa6\xd9\x00\xaa\x00\x62\xce\x6c'
_ASF_CONTENT_DESC = b'\x33\x26\xb2\x75\x8e\x66\xcf\x11\xa6\xd9\x00\xaa\x00\x62\xce\x6c'
_ASF_EXT_CONTENT_DESC = b'\x40\xa4\xd0\xd2\x07\xe3\xd2\x11\x97\xf0\x00\xa0\xc9\x5e\xa8\x50'

_ASF_ECD_KEYS = {
    'WM/AlbumTitle': 'album', 'WM/AlbumArtist': 'album_artist',
    'WM/Genre': 'genre', 'WM/TrackNumber': 'track', 'WM/PartOfSet': 'disc',
    'WM/Year': 'year',
}


def _read_asf(f):
    head = f.read(24)
    if len(head) < 24 or head[:16] != _ASF_HEADER:
        return {}
    hsize = struct.unpack('<Q', head[16:24])[0]
    if hsize < 24 or hsize > 64 * 1024 * 1024:
        return {}
    payload = f.read(hsize - 24)
    if len(payload) < 6:
        return {}
    count = struct.unpack('<I', payload[:4])[0]
    pos = 6
    out = {}
    for _ in range(min(count, 256)):
        if pos + 24 > len(payload):
            break
        guid = payload[pos:pos + 16]
        osize = struct.unpack('<Q', payload[pos + 16:pos + 24])[0]
        if osize < 24 or pos + osize > len(payload):
            break
        content = payload[pos + 24:pos + osize]
        if guid == _ASF_CONTENT_DESC:
            _parse_asf_content_desc(content, out)
        elif guid == _ASF_EXT_CONTENT_DESC:
            _parse_asf_ext_desc(content, out)
        pos += osize
    return out


def _asf_u16(raw):
    try:
        return raw.decode('utf-16-le', 'replace').rstrip('\x00')
    except Exception:
        return ''


def _parse_asf_content_desc(content, out):
    if len(content) < 10:
        return
    lens = struct.unpack('<5H', content[:10])
    pos = 10
    fields = ['title', 'artist', 'copyright', 'description', 'rating']
    for name, ln in zip(fields, lens):
        if pos + ln > len(content):
            break
        raw = content[pos:pos + ln]
        pos += ln
        if name in ('title', 'artist') and name not in out:
            val = _asf_u16(raw).strip()
            if val:
                out[name] = val


def _parse_asf_ext_desc(content, out):
    if len(content) < 2:
        return
    count = struct.unpack('<H', content[:2])[0]
    pos = 2
    for _ in range(min(count, 1024)):
        if pos + 2 > len(content):
            break
        nlen = struct.unpack('<H', content[pos:pos + 2])[0]
        pos += 2
        if pos + nlen + 4 > len(content):
            break
        name = _asf_u16(content[pos:pos + nlen])
        pos += nlen
        vtype = struct.unpack('<H', content[pos:pos + 2])[0]
        vlen = struct.unpack('<H', content[pos + 2:pos + 4])[0]
        pos += 4
        if pos + vlen > len(content):
            break
        raw = content[pos:pos + vlen]
        pos += vlen
        key = _ASF_ECD_KEYS.get(name)
        if key and key not in out and vtype == 0:
            val = _asf_u16(raw).strip()
            if val:
                out[key] = val


# ============================================================
# OGG（Vorbis / Opus）：OggS 页 + 段表拼包，读第二个包里的注释头
# ============================================================

def _ogg_packets(f, max_packets=3, max_bytes=2 * 1024 * 1024):
    """按 Ogg 页的段表（lacing）拼出前几个完整包；页数/字节数都有上限。"""
    packets = []
    cur = bytearray()
    total = 0
    for _ in range(64):
        hdr = f.read(27)
        if len(hdr) < 27 or hdr[:4] != b'OggS':
            break
        nseg = hdr[26]
        segs = f.read(nseg)
        if len(segs) < nseg:
            break
        need = sum(segs)
        body = f.read(need)
        if len(body) < need:
            break
        total += need
        pos = 0
        for seg in segs:
            cur += body[pos:pos + seg]
            pos += seg
            if seg < 255:                        # 最后一段不足 255 字节表示包结束
                packets.append(bytes(cur))
                cur = bytearray()
                if len(packets) >= max_packets:
                    return packets
        if total > max_bytes:
            break
    return packets


def _read_ogg(f):
    pk = _ogg_packets(f)
    if len(pk) < 2:
        return {}
    if pk[0][:7] == b'\x01vorbis' and pk[1][:7] == b'\x03vorbis':
        return _parse_vorbis(pk[1][7:])          # Vorbis 注释块与 FLAC 同一布局
    if pk[0][:8] == b'OpusHead' and pk[1][:8] == b'OpusTags':
        return _parse_vorbis(pk[1][8:])          # OpusTags 同为小端长度 + 条数
    return {}


# ============================================================
# WAV：RIFF 容器里的 LIST/INFO 与 id3 块
# ============================================================

_WAV_INFO_KEYS = {
    b'INAM': 'title', b'IART': 'artist', b'IPRD': 'album',
    b'ICRD': 'year', b'IGNR': 'genre', b'ITRK': 'track',
}


def _wav_text(raw):
    raw = raw.rstrip(b'\x00')
    for enc in ('utf-8', 'gbk', 'latin-1'):
        try:
            return raw.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return ''


def _read_wav(f):
    head = f.read(12)
    if len(head) < 12 or head[:4] != b'RIFF' or head[8:12] != b'WAVE':
        return {}
    out = {}
    for _ in range(64):
        ch = f.read(8)
        if len(ch) < 8:
            break
        tag = ch[:4]
        size = struct.unpack('<I', ch[4:8])[0]
        pad = size & 1
        if tag == b'LIST':
            if size <= 0 or size > 4 * 1024 * 1024:
                break
            data = f.read(size)
            if data[:4] == b'INFO':
                pos = 4
                while pos + 8 <= len(data):
                    sid = data[pos:pos + 4]
                    ln = struct.unpack('<I', data[pos + 4:pos + 8])[0]
                    pos += 8
                    if pos + ln > len(data):
                        break
                    key = _WAV_INFO_KEYS.get(sid)
                    if key and key not in out:
                        val = _wav_text(data[pos:pos + ln])
                        if val:
                            out[key] = val
                    pos += ln + (ln & 1)
        elif tag in (b'id3 ', b'ID3 '):
            if size <= 0 or size > 4 * 1024 * 1024:
                break
            data = f.read(size)
            out.update(_read_id3v2(io.BytesIO(data)))   # ID3 块比 LIST/INFO 更全，优先采用
        else:
            if size > 64 * 1024 * 1024:          # 音频数据 / 未知巨块：只跳过，继续找后面的元数据
                break
            f.seek(size, 1)
        if pad:
            f.seek(1, 1)
    return out


def _read_by_head(f, head):
    if head[:4] == b'fLaC':
        return _read_flac(f)
    if head[:4] == b'OggS':
        return _read_ogg(f)
    if head[:4] == b'RIFF' and head[8:12] == b'WAVE':
        return _read_wav(f)
    if head[:3] == b'ID3':
        return _read_id3v2(f)
    if head[4:8] in (b'ftyp', b'moov', b'mdat', b'free', b'wide', b'skip') and head[0] == 0:
        return _read_mp4(f)
    if head[:16] == _ASF_HEADER:
        return _read_asf(f)
    return {}


def _read_any(f):
    head = f.read(16)
    f.seek(0)
    return _read_by_head(f, head)


def read_meta(path):
    """
    读音乐标签。返回 dict，可能含 title / artist / album / album_artist / genre /
    track / year。读不到返回 {}，任何异常都吞掉（损坏文件不能让整次扫描崩）。
    """
    try:
        if not os.path.isfile(path):
            return {}
        with open(path, 'rb') as f:
            return _read_any(f)
    except (OSError, struct.error, ValueError, IndexError):
        return {}


def read_meta_bytes(data):
    """从内存字节读标签（写回后校验用，不落盘）。"""
    try:
        return _read_any(io.BytesIO(data))
    except (OSError, struct.error, ValueError, IndexError):
        return {}


def track_no(s):
    """把 '3/12' 取成 '3'；纯数字原样；其它返回空。"""
    s = str(s or '').strip()
    if not s:
        return ''
    head = s.split('/')[0].strip()
    return head if head.isdigit() else ''
