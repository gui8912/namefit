# -*- coding: utf-8 -*-
"""音乐标签修正：把标题 / 歌手 / 专辑 / 专辑歌手 / 流派里的繁体字改为简体，并写回音频文件。

支持的格式：
- MP3：ID3v2.3 / v2.4 文本帧（TIT2 / TPE1 / TALB / TPE2 / TCON）
- M4A / MP4：iTunes ilst（©nam / ©ART / ©alb / aART / ©gen）
- WMA / ASF：Content Description（标题/作者）+ Extended Content Description（专辑/专辑歌手/流派）
- FLAC：Vorbis Comment（TITLE / ARTIST / ALBUM / ALBUMARTIST / GENRE）

安全约定：
- 只改这些文本字段，其它字节（音频数据、封面、其它帧/块）原样保留；
- 同目录临时文件 + fsync + os.replace 原子替换，替换后把 mtime 还原；
- 写后立即用读取器回读校验，全部字段符合预期才替换原文件；
- 每批写 data/tag_journals/<id>.json，可按批回滚（回滚 = 把原值再写回去）。
"""
import io
import json
import os
import struct
import threading
import time
import traceback
import uuid

from . import id3, text_norm

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, 'data')
TAG_JOURNALS = os.path.join(DATA, 'tag_journals')
_LOCK = threading.RLock()

FIELDS = (('title', '标题'), ('artist', '歌手'), ('album', '专辑'),
          ('album_artist', '专辑歌手'), ('genre', '流派'))
FIELD_LABELS = dict(FIELDS)

EXT_FORMATS = {'mp3': 'id3', 'flac': 'flac', 'm4a': 'mp4', 'mp4': 'mp4',
               'wma': 'asf', 'asf': 'asf'}

SUPPORTED_EXTS = tuple('.' + k for k in ('mp3', 'flac', 'm4a', 'mp4', 'wma', 'asf'))


class TagError(Exception):
    """标签结构不支持 / 损坏 / 写入校验失败；调用方按跳过处理，不动原文件。"""


def format_of(path):
    ext = os.path.splitext(path)[1].lower().lstrip('.')
    return EXT_FORMATS.get(ext)


def changes_for_meta(meta):
    """返回 {字段: (原值, 新值)}；只含「有繁体且转简后会变」的字段。"""
    out = {}
    for key, _label in FIELDS:
        v = str(meta.get(key) or '')
        if not v:
            continue
        nv = text_norm.to_simplified(v)
        if nv and nv != v:
            out[key] = (v, nv)
    return out


# ============================================================
# MP3 / ID3v2
# ============================================================

_ID3_FRAMES = {'title': 'TIT2', 'artist': 'TPE1', 'album': 'TALB',
               'album_artist': 'TPE2', 'genre': 'TCON'}


def _syncsafe_enc(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def _id3_new_frames(values, ver, seen):
    """给缺失字段生成 UTF-16+BOM 文本帧（v2.3 / v2.4）。"""
    out = bytearray()
    for key, fid in _ID3_FRAMES.items():
        nv = values.get(key)
        if not nv:
            continue
        fb = fid.encode('ascii')
        if fb in seen:
            continue
        blob = b'\x01\xff\xfe' + str(nv).encode('utf-16-le')
        fsize_b = _syncsafe_enc(len(blob)) if ver == 4 else struct.pack('>I', len(blob))
        out += fb + fsize_b + b'\x00\x00' + blob
        seen.add(fb)
    return bytes(out)


def _rewrite_id3(data, values, create=False):
    if data[:3] != b'ID3' or len(data) < 10:
        if not create:
            raise TagError('缺少 ID3v2 标签头')
        body = _id3_new_frames(values, 3, set())
        if not body:
            return None
        return b'ID3\x03\x00\x00' + _syncsafe_enc(len(body)) + body + data
    ver, flags = data[3], data[5]
    if ver not in (3, 4):
        raise TagError('仅支持 ID3v2.3 / v2.4（当前 v2.%d）' % ver)
    if flags & 0x1F:
        raise TagError('标签带扩展/页脚/非同步标志，未自动修改')
    size = id3._syncsafe(data[6:10])
    if size <= 0 or 10 + size > len(data):
        raise TagError('ID3 标签长度异常')
    body = data[10:10 + size]
    rest = data[10 + size:]
    key_by_fid = {fid: key for key, fid in _ID3_FRAMES.items()}
    out = bytearray()
    pos = 0
    changed = False
    seen = set()
    while pos + 10 <= len(body):
        fid_b = body[pos:pos + 4]
        if fid_b[0] == 0:          # padding 起点，后面原样保留
            break
        if not id3._valid_fid(fid_b):
            raise TagError('ID3 帧结构损坏，未自动修改')
        raw_size = body[pos + 4:pos + 8]
        fsize = id3._syncsafe(raw_size) if ver == 4 else struct.unpack('>I', raw_size)[0]
        if fsize <= 0 or pos + 10 + fsize > len(body):
            raise TagError('ID3 帧长度异常，未自动修改')
        fflags = body[pos + 8:pos + 10]
        payload = body[pos + 10:pos + 10 + fsize]
        seen.add(fid_b)
        key = key_by_fid.get(fid_b.decode('ascii', 'replace'))
        nv = values.get(key) if key else None
        if nv is not None:
            if fflags != b'\x00\x00':
                raise TagError('帧 %s 带特殊标志，未自动修改' % fid_b.decode('ascii', 'replace'))
            if id3._decode_id3_text(payload) != nv:
                # 统一写 UTF-16 + BOM（v2.3 也完全合法，避免 UTF-8 在 v2.3 的兼容性问题）
                blob = b'\x01\xff\xfe' + nv.encode('utf-16-le')
                fsize_b = _syncsafe_enc(len(blob)) if ver == 4 else struct.pack('>I', len(blob))
                out += fid_b + fsize_b + b'\x00\x00' + blob
                pos += 10 + fsize
                changed = True
                continue
        out += body[pos:pos + 10 + fsize]
        pos += 10 + fsize
    new_frames = _id3_new_frames(values, ver, seen) if create else b''
    if new_frames:
        changed = True
    if not changed:
        return None
    out += new_frames
    out += body[pos:]
    new_body = bytes(out)
    hdr = b'ID3' + bytes([ver, 0, 0]) + _syncsafe_enc(len(new_body))
    return hdr + new_body + rest


# ============================================================
# FLAC / Vorbis Comment
# ============================================================

_FLAC_KEYS = {'title': 'TITLE', 'artist': 'ARTIST', 'album': 'ALBUM',
              'album_artist': 'ALBUMARTIST', 'genre': 'GENRE'}


def _rewrite_vorbis(block, values, create=False):
    keymap = {v: k for k, v in _FLAC_KEYS.items()}
    try:
        pos = 0
        vlen = struct.unpack('<I', block[pos:pos + 4])[0]
        vendor = block[4:4 + vlen]
        pos = 4 + vlen
        count = struct.unpack('<I', block[pos:pos + 4])[0]
        pos += 4
        if count > 4096:
            raise TagError('Vorbis Comment 条目过多')
        items = []
        seen_fields = set()
        did = False
        for _ in range(count):
            ln = struct.unpack('<I', block[pos:pos + 4])[0]
            pos += 4
            raw = block[pos:pos + ln]
            if len(raw) < ln:
                raise TagError('Vorbis Comment 截断')
            pos += ln
            k, sep, v = raw.partition(b'=')
            field = keymap.get(k.decode('ascii', 'replace').upper()) if sep else None
            if field:
                seen_fields.add(field)
            nv = values.get(field) if field else None
            if nv is not None and v.decode('utf-8', 'replace') != nv:
                raw = k + b'=' + nv.encode('utf-8')
                did = True
            items.append(raw)
    except struct.error:
        raise TagError('Vorbis Comment 结构损坏')
    if create:
        for field, vkey in _FLAC_KEYS.items():
            nv = values.get(field)
            if nv and field not in seen_fields:
                items.append(vkey.encode('ascii') + b'=' + str(nv).encode('utf-8'))
                seen_fields.add(field)
                did = True
    if not did:
        return block, False
    nb = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(items))
    for raw in items:
        nb += struct.pack('<I', len(raw)) + raw
    return nb, True


def _rewrite_flac(data, values, create=False):
    if data[:4] != b'fLaC':
        raise TagError('不是 FLAC 文件')
    pos = 4
    out = bytearray(b'fLaC')
    changed = False
    while pos + 4 <= len(data):
        h = data[pos]
        last = bool(h & 0x80)
        btype = h & 0x7F
        blen = int.from_bytes(data[pos + 1:pos + 4], 'big')
        if pos + 4 + blen > len(data):
            raise TagError('FLAC 元数据块损坏')
        block = data[pos + 4:pos + 4 + blen]
        if btype == 4:
            nb, did = _rewrite_vorbis(block, values, create)
            if did:
                block = nb
                changed = True
        out += bytes([h]) + len(block).to_bytes(3, 'big') + block
        pos += 4 + blen
        if last:
            break
    if not changed:
        return None
    out += data[pos:]           # 音频帧原样接在后面
    return bytes(out)


# ============================================================
# WMA / ASF
# ============================================================

_ASF_ECD_WRITE = {v: k for k, v in id3._ASF_ECD_KEYS.items()}
_ASF_ECD_ADD = {v: k for k, v in id3._ASF_ECD_KEYS.items()}


def _rewrite_asf_cd(content, values):
    if len(content) < 10:
        return content, False
    lens = struct.unpack('<5H', content[:10])
    pos = 10
    raws = []
    for ln in lens:
        if pos + ln > len(content):
            return content, False
        raws.append(content[pos:pos + ln])
        pos += ln
    tail = content[pos:]
    changed = False
    for i, field in ((0, 'title'), (1, 'artist')):
        nv = values.get(field)
        if nv is None:
            continue
        if id3._asf_u16(raws[i]) != nv:
            raws[i] = nv.encode('utf-16-le')
            changed = True
    if not changed:
        return content, False
    newlens = [len(r) for r in raws]
    if any(l > 0xFFFF for l in newlens):
        raise TagError('WMA 标签字段过长')
    return struct.pack('<5H', *newlens) + b''.join(raws) + tail, True


def _rewrite_asf_ecd(content, values, create=False):
    if len(content) < 2:
        return content, False
    count = struct.unpack('<H', content[:2])[0]
    pos = 2
    parts = []
    seen_fields = set()
    changed = False
    for _ in range(count):
        if pos + 2 > len(content):
            raise TagError('WMA 扩展标签损坏')
        nlen = struct.unpack('<H', content[pos:pos + 2])[0]
        pos += 2
        if pos + nlen + 4 > len(content):
            raise TagError('WMA 扩展标签损坏')
        name_raw = content[pos:pos + nlen]
        pos += nlen
        vtype, vlen = struct.unpack('<HH', content[pos:pos + 4])
        pos += 4
        if pos + vlen > len(content):
            raise TagError('WMA 扩展标签损坏')
        val = content[pos:pos + vlen]
        pos += vlen
        field = id3._ASF_ECD_KEYS.get(id3._asf_u16(name_raw))
        if field:
            seen_fields.add(field)
        nv = values.get(field) if field else None
        if nv is not None and vtype == 0:
            if id3._asf_u16(val) != nv:
                val = nv.encode('utf-16-le')
                if len(val) > 0xFFFF:
                    raise TagError('WMA 标签字段过长')
                changed = True
        parts.append(struct.pack('<H', nlen) + name_raw
                     + struct.pack('<HH', vtype, len(val)) + val)
    if create:
        for field, name in _ASF_ECD_ADD.items():
            nv = values.get(field)
            if not nv or field in seen_fields:
                continue
            name_raw = name.encode('utf-16-le')
            val = str(nv).encode('utf-16-le')
            if len(val) > 0xFFFF or len(name_raw) > 0xFFFF:
                raise TagError('WMA 标签字段过长')
            parts.append(struct.pack('<H', len(name_raw)) + name_raw
                         + struct.pack('<HH', 0, len(val)) + val)
            count += 1
            changed = True
    if not changed:
        return content, False
    return struct.pack('<H', count) + b''.join(parts) + content[pos:], True


def _rewrite_asf(data, values, create=False):
    if len(data) < 24 or data[:16] != id3._ASF_HEADER:
        raise TagError('不是 WMA/ASF 文件')
    hsize = struct.unpack('<Q', data[16:24])[0]
    if hsize < 30 or hsize > len(data):
        raise TagError('ASF 头长度异常')
    payload = data[24:hsize]
    count = struct.unpack('<I', payload[:4])[0]
    rest_hdr = payload[4:6]
    pos = 6
    objs = []
    changed = False
    saw_ecd = False
    for _ in range(count):
        if pos + 24 > len(payload):
            raise TagError('ASF 头对象截断')
        guid = payload[pos:pos + 16]
        osize = struct.unpack('<Q', payload[pos + 16:pos + 24])[0]
        if osize < 24 or pos + osize > len(payload):
            raise TagError('ASF 头对象长度异常')
        content = payload[pos + 24:pos + osize]
        if guid == id3._ASF_CONTENT_DESC:
            content, did = _rewrite_asf_cd(content, values)
        elif guid == id3._ASF_EXT_CONTENT_DESC:
            saw_ecd = True
            content, did = _rewrite_asf_ecd(content, values, create)
        else:
            did = False
        if did:
            changed = True
        objs.append((guid, content))
        pos += osize
    if create and not saw_ecd:
        extra = {k: v for k, v in values.items()
                 if k in ('album', 'album_artist', 'genre') and v}
        if extra:
            new_ecd, _did = _rewrite_asf_ecd(b'\x00\x00', extra, True)
            objs.append((id3._ASF_EXT_CONTENT_DESC, new_ecd))
            changed = True
    if not changed:
        return None
    new_payload = struct.pack('<I', len(objs)) + rest_hdr   # 对象数可能因新增 ECD 变化
    for guid, content in objs:
        new_payload += guid + struct.pack('<Q', 24 + len(content)) + content
    new_hsize = 24 + len(new_payload)
    return data[:16] + struct.pack('<Q', new_hsize) + new_payload + data[hsize:]


# ============================================================
# M4A / MP4（iTunes ilst）
# ============================================================

_MP4_ITEM_KEYS = {
    'title': b'\xa9nam', 'artist': b'\xa9ART', 'album': b'\xa9alb',
    'album_artist': b'aART', 'genre': b'\xa9gen',
}


def _mp4_box(typ, payload):
    size = len(payload) + 8
    if size > 0xFFFFFFFF:
        raise TagError('MP4 块过大')
    return struct.pack('>I', size) + typ + payload


def _b_atoms(buf, start, end):
    res = []
    pos = start
    while pos + 8 <= end:
        size = struct.unpack('>I', buf[pos:pos + 4])[0]
        typ = buf[pos + 4:pos + 8]
        hdr = 8
        if size == 1:
            if pos + 16 > end:
                raise TagError('MP4 结构损坏')
            size = struct.unpack('>Q', buf[pos + 8:pos + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            raise TagError('MP4 块长度异常')
        res.append((typ, pos, hdr, size))
        pos += size
    return res


def _mp4_item_value(buf, start, end):
    """返回 (dtype, text)；找不到文本 data 块返回 (None, '')。"""
    for typ, p, h, s in _b_atoms(buf, start, end):
        if typ != b'data':
            continue
        pl = p + h
        if s - h < 8:
            continue
        dtype = struct.unpack('>I', buf[pl:pl + 4])[0] & 0xFFFFFF
        raw = buf[pl + 8:p + s]
        try:
            if dtype == 1:
                return 1, raw.decode('utf-8', 'replace').strip('\x00').strip()
            if dtype == 2:
                return 2, raw.decode('utf-16-be', 'replace').strip('\x00').strip()
        except UnicodeDecodeError:
            return None, ''
    return None, ''


def _mp4_rebuild_ilst(buf, start, end, values, create=False):
    out = bytearray()
    changed = False
    seen_keys = set()
    for typ, p, h, s in _b_atoms(buf, start, end):
        key = None
        for fkey, box in _MP4_ITEM_KEYS.items():
            if box == typ:
                key = fkey
                break
        if key:
            seen_keys.add(key)
        nv = values.get(key) if key else None
        if nv is None:
            out += buf[p:p + s]
            continue
        kids = _b_atoms(buf, p + h, p + s)
        item_changed = False
        item_parts = bytearray()
        for kt, kp, kh, ks in kids:
            raw = buf[kp:kp + ks]
            if kt == b'data' and not item_changed:
                pl = kp + kh
                if ks - kh >= 8:
                    dtype = struct.unpack('>I', buf[pl:pl + 4])[0] & 0xFFFFFF
                    cur = None
                    if dtype == 1:
                        cur = buf[pl + 8:kp + ks].decode('utf-8', 'replace').strip('\x00').strip()
                        enc_new = nv.encode('utf-8')
                    elif dtype == 2:
                        cur = buf[pl + 8:kp + ks].decode('utf-16-be', 'replace').strip('\x00').strip()
                        enc_new = nv.encode('utf-16-be')
                    if cur is not None and cur != nv:
                        raw = _mp4_box(b'data', buf[pl:pl + 8] + enc_new)
                        item_changed = True
                        changed = True
            item_parts += raw
        out += _mp4_box(typ, bytes(item_parts)) if item_changed else buf[p:p + s]
    if create:
        for fkey, box in _MP4_ITEM_KEYS.items():
            nv = values.get(fkey)
            if not nv or fkey in seen_keys:
                continue
            data_box = _mp4_box(b'data', struct.pack('>I', 1) + b'\x00\x00\x00\x00'
                                + str(nv).encode('utf-8'))
            out += _mp4_box(box, data_box)
            seen_keys.add(fkey)
            changed = True
    return bytes(out), changed


def _mp4_rebuild_path(buf, start, end, path, values, create=False):
    """沿 path 下钻，返回 (重建后的子块串, changed)。"""
    out = bytearray()
    changed = False
    for typ, p, h, s in _b_atoms(buf, start, end):
        raw = buf[p:p + s]
        if not changed and typ == path[0]:
            if len(path) == 1:
                inner, ch = _mp4_rebuild_ilst(buf, p + h, p + s, values, create)
                if ch:
                    raw = _mp4_box(typ, inner)
                    changed = True
            else:
                skip = 4 if typ == b'meta' else 0     # meta 是 fullbox
                inner, ch = _mp4_rebuild_path(buf, p + h + skip, p + s, path[1:], values, create)
                if ch:
                    raw = _mp4_box(typ, buf[p + h:p + h + skip] + inner)
                    changed = True
        out += raw
    return bytes(out), changed


def _shift_chunk_offsets(buf, start, end, delta):
    """把 stco / co64 表里每个块偏移加上 delta（moov 在 mdat 前面时必须做）。"""
    out = bytearray()
    for typ, p, h, s in _b_atoms(buf, start, end):
        raw = bytearray(buf[p:p + s])
        if typ in (b'moov', b'trak', b'mdia', b'minf', b'stbl'):
            inner = _shift_chunk_offsets(buf, p + h, p + s, delta)
            raw = bytearray(buf[p:p + h]) + bytearray(inner)
        elif typ in (b'stco', b'co64'):
            w = 4 if typ == b'stco' else 8
            count = struct.unpack('>I', buf[p + h + 4:p + h + 8])[0]
            off = p + h + 8
            if off + count * w > p + s:
                raise TagError('MP4 偏移表损坏')
            # 直接重写这块载荷里的偏移值
            payload = bytearray(buf[p + h:p + s])
            for i in range(count):
                o = struct.unpack('>I' if w == 4 else '>Q', payload[8 + i * w:8 + (i + 1) * w])[0]
                no = o + delta
                if w == 4 and no > 0xFFFFFFFF:
                    raise TagError('MP4 偏移超出 32 位范围')
                payload[8 + i * w:8 + (i + 1) * w] = no.to_bytes(w, 'big')
            raw = bytearray(buf[p:p + h]) + payload
        out += raw
    return bytes(out)


def _top_atoms(data):
    """顶层块解析：遇到残缺/非块尾部就停，返回 (完整块列表, 尾部起点)。

    严格解析 `_b_atoms` 保持不动（moov 内部必须严密）；顶层放宽是为了兼容
    少数 M4A 在完整 mdat 后面附了一段非标准尾部数据（实测某个 Beyond 合集 86KB）。
    """
    total = len(data)
    res = []
    pos = 0
    while pos + 8 <= total:
        size = struct.unpack('>I', data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        hdr = 8
        if size == 1:
            if pos + 16 > total:
                break
            size = struct.unpack('>Q', data[pos + 8:pos + 16])[0]
            hdr = 16
        elif size == 0:
            size = total - pos
        if size < hdr or pos + size > total:
            break
        res.append((typ, pos, hdr, size))
        pos += size
    return res, pos


def _rewrite_mp4(data, values, create=False):
    if len(data) < 16:
        raise TagError('MP4 文件为空')
    top, tail_start = _top_atoms(data)
    types = [a[0] for a in top]
    if tail_start < len(data) and b'mdat' not in types:
        raise TagError('MP4 块长度异常')
    if b'moof' in types:
        raise TagError('分片 MP4（moof）暂不支持修改标签')
    if b'moov' not in types:
        raise TagError('找不到 moov 块')
    moov_idx = types.index(b'moov')
    _mt, moff, mhdr, msize = top[moov_idx]
    if mhdr != 8:
        raise TagError('moov 块为 64 位长度，暂不支持')
    new_payload, changed = _mp4_rebuild_path(
        data, moff + mhdr, moff + msize, [b'udta', b'meta', b'ilst'], values, create)
    if not changed:
        return None
    new_moov = _mp4_box(b'moov', new_payload)
    delta = len(new_moov) - msize
    if delta:
        has_later_mdat = any(t == b'mdat' and off > moff for t, off, _h, _s in top)
        if has_later_mdat:
            new_moov = _shift_chunk_offsets(new_moov, 0, len(new_moov), delta)
    out = bytearray()
    for i, (typ, off, h, s) in enumerate(top):
        if i == moov_idx:
            out += new_moov
        else:
            out += data[off:off + s]
    if tail_start < len(data):
        out += data[tail_start:]               # 尾部非标准数据原样保留，不参与改写
    return bytes(out)


# ============================================================
# 统一入口
# ============================================================

def rewrite_bytes(fmt, data, values, create=False):
    """按格式重写标签字节；无实际变化返回 None。create=True 时允许新增缺失字段。"""
    if fmt == 'id3':
        return _rewrite_id3(data, values, create)
    if fmt == 'flac':
        return _rewrite_flac(data, values, create)
    if fmt == 'asf':
        return _rewrite_asf(data, values, create)
    if fmt == 'mp4':
        return _rewrite_mp4(data, values, create)
    raise TagError('不支持的标签格式')


def _temp_path(path):
    d, name = os.path.split(path)
    tag = '.tagfix-%s' % uuid.uuid4().hex[:8]
    return os.path.join(d, '.' + name + tag)


def apply_values(path, values, create=False):
    """把 values（{字段: 新值}）写进文件标签；返回 True 表示真的写了。

    默认只接受文件里本来就有的字段；create=True 时允许新增缺失字段（按文件名补全）。
    写后回读校验，全部字段一致才原子替换原文件。
    """
    fmt = format_of(path)
    if not fmt:
        raise TagError('不支持修改该格式的标签')
    meta = id3.read_meta(path)
    real = {}
    for k, v in (values or {}).items():
        if k not in FIELD_LABELS or v is None:
            continue
        v = str(v)
        cur = str(meta.get(k) or '')
        if cur == '' and not create:
            continue                      # 文件里没有该字段：不凭空新建
        if cur != v:
            real[k] = v
    if not real:
        return False
    with open(path, 'rb') as f:
        data = f.read()
    new_data = rewrite_bytes(fmt, data, real, create)
    if new_data is None:
        return False
    # 回读校验：目标字段都变成新值，其余字段与原来一致
    meta2 = id3.read_meta_bytes(new_data)
    for k in FIELD_LABELS:
        want = real.get(k, meta.get(k, ''))
        if str(meta2.get(k, '') or '') != str(want or ''):
            raise TagError('写入后校验未通过（%s）' % FIELD_LABELS.get(k, k))
    st = os.stat(path)
    tmp = _temp_path(path)
    try:
        with open(tmp, 'wb') as f:
            f.write(new_data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    try:
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    except OSError:
        pass
    return True


# ============================================================
# 批量执行 + 日志 + 回滚
# ============================================================

def _journal_path(jid):
    return os.path.join(TAG_JOURNALS, '%s.json' % jid)


def _write_journal(j):
    os.makedirs(TAG_JOURNALS, exist_ok=True)
    p = _journal_path(j['id'])
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(j, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _load_journal(jid):
    if not jid or any(c in str(jid) for c in '/\\..:'):
        return None
    p = _journal_path(jid)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def _prune_journals(keep=300):
    try:
        fs = [os.path.join(TAG_JOURNALS, x) for x in os.listdir(TAG_JOURNALS)
              if x.endswith('.json')]
        if len(fs) <= keep:
            return
        fs.sort(key=lambda p: os.path.getmtime(p))
        for p in fs[:len(fs) - keep]:
            try:
                os.remove(p)
            except OSError:
                pass
    except OSError:
        pass


def plan_changes(path):
    """读一个文件，返回 {字段: (原值, 新值)}；读不到/不支持返回 {}。"""
    if not os.path.isfile(path) or not format_of(path):
        return {}
    return changes_for_meta(id3.read_meta(path))


# ============================================================
# 进度（内存）+ 异步任务：HTTP 请求立即返回，前端轮询 /api/tags/progress
# ============================================================

_PROGRESS = {}
_PROGRESS_ORDER = []
_PROGRESS_LOCK = threading.Lock()


def _set_state(st, **kw):
    if st is None:
        return
    with _PROGRESS_LOCK:
        st.update(kw)


def _new_job(kind, jid=None, total=0, root=''):
    if not jid:
        jid = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
    st = {
        'jid': jid, 'kind': kind, 'status': 'running', 'phase': 'preparing',
        'total': total, 'check_total': total, 'checked': 0,
        'processed': 0, 'done': 0, 'failed_count': 0, 'skipped_count': 0,
        'restored': 0, 'current': '', 'error': '', 'root': root,
        'started': time.time(), 'finished': 0, 'journal_id': jid, 'result': None,
    }
    with _PROGRESS_LOCK:
        _PROGRESS[jid] = st
        if jid in _PROGRESS_ORDER:
            _PROGRESS_ORDER.remove(jid)
        _PROGRESS_ORDER.append(jid)
        while len(_PROGRESS_ORDER) > 30:
            _PROGRESS.pop(_PROGRESS_ORDER.pop(0), None)
    return st


def get_progress(jid):
    """返回任务进度副本；服务重启后内存里没有则从日志文件还原终态。"""
    if not isinstance(jid, str) or not jid:
        return {'ok': False, 'error': '缺少任务 id'}
    with _PROGRESS_LOCK:
        st = _PROGRESS.get(jid)
        if st:
            out = dict(st)
            res = out.get('result')
            out['result'] = dict(res) if isinstance(res, dict) else res
            out['ok'] = True
            return out
    j = _load_journal(jid)
    if not j:
        return {'ok': False, 'error': '找不到该任务（可能已过期）'}
    moves = j.get('moves') or []
    status = j.get('status') or ''
    done = int(j.get('done') or 0)
    failed = j.get('failed') or []
    if status == 'running' or j.get('rolling_back'):
        status = 'interrupted'
    res = {'ok': status == 'done' and not failed and done > 0, 'journal_id': jid,
           'done': done, 'failed': failed, 'skipped': j.get('skipped') or [],
           'total': j.get('total') or len(moves)}
    if j.get('rolled_back'):
        res['restored'] = int(j.get('restored') or 0)
        res['rolled_back'] = True
    return {'ok': True, 'jid': jid, 'kind': 'apply', 'status': status,
            'phase': 'writing' if status == 'interrupted' else 'done',
            'total': len(moves), 'check_total': len(moves), 'checked': len(moves),
            'processed': len(moves), 'done': done, 'failed_count': len(failed),
            'skipped_count': len(j.get('skipped') or []),
            'restored': int(j.get('restored') or 0), 'current': '', 'error': '',
            'finished': 0, 'result': res}


def apply_batch(root, items, note='', state=None, jid=None):
    """items: [{'path': 绝对路径}]；逐文件重新计算转换并写回。

    state 传入时同步更新进度（异步任务用）；日志在写入过程中按秒落盘，
    服务中途被杀也能在记录里看到并回滚已完成的部分。
    """
    with _LOCK:
        st = state
        if st is None:
            st = _new_job('apply', jid=jid, total=len(items or []),
                          root=os.path.abspath(root) if root else '')
        jid = st['jid']
        valid = []
        skipped = []
        seen = set()
        raw_items = items or []
        _set_state(st, phase='preparing', check_total=len(raw_items), checked=0, current='')
        for idx, it in enumerate(raw_items):
            path = it.get('path') if isinstance(it, dict) else None
            if not isinstance(path, str) or not path.strip():
                skipped.append({'path': '（无效条目）', 'reason': '缺少文件路径'})
                _set_state(st, checked=idx + 1)
                continue
            path = os.path.abspath(path)
            k = os.path.normcase(path)
            if k in seen:
                skipped.append({'path': path, 'reason': '同一文件重复提交'})
                _set_state(st, checked=idx + 1)
                continue
            seen.add(k)
            if not os.path.isfile(path):
                skipped.append({'path': path, 'reason': '文件不存在'})
                _set_state(st, checked=idx + 1)
                continue
            if not format_of(path):
                skipped.append({'path': path, 'reason': '不支持修改该格式的标签'})
                _set_state(st, checked=idx + 1)
                continue
            meta = id3.read_meta(path)
            explicit = it.get('values') if isinstance(it, dict) else None
            if isinstance(explicit, dict):
                ch = {}
                for k, v in explicit.items():
                    if k not in FIELD_LABELS or not isinstance(v, str) or not v.strip():
                        continue
                    cur = str(meta.get(k) or '')
                    v = v.strip()
                    if cur != v:
                        ch[k] = (cur, v)
                if not ch:
                    skipped.append({'path': path, 'reason': '无需补全（已有值或建议为空）'})
                    _set_state(st, checked=idx + 1)
                    continue
                valid.append((path, ch, True))
            else:
                ch = changes_for_meta(meta)
                if not ch:
                    skipped.append({'path': path, 'reason': '标签已无需修正'})
                    _set_state(st, checked=idx + 1)
                    continue
                valid.append((path, ch, False))
            _set_state(st, checked=idx + 1, current=os.path.basename(path))
        if not valid:
            res = {'ok': False, 'done': 0, 'failed': [], 'skipped': skipped,
                   'error': '没有需要修正的文件'}
            _set_state(st, status='failed', phase='done', finished=time.time(),
                       done=0, failed_count=0, skipped_count=len(skipped),
                       result=res, error=res['error'])
            return res

        journal = {
            'id': jid, 'root': os.path.abspath(root) if root else '',
            'created': time.time(),
            'created_str': time.strftime('%Y-%m-%d %H:%M:%S'),
            'note': note, 'status': 'running', 'total': len(valid),
            'moves': [], 'skipped': skipped, 'failed': [], 'done': 0,
            'rolled_back': False,
        }
        _write_journal(journal)
        _set_state(st, phase='writing', total=len(valid), processed=0, done=0,
                   failed_count=0, skipped_count=len(skipped), current='')

        moves = []
        failed = []
        done = 0
        last_flush = time.time()
        for idx, (path, ch, create) in enumerate(valid):
            old = {k: v[0] for k, v in ch.items()}
            new = {k: v[1] for k, v in ch.items()}
            rec = {'path': path, 'old': old, 'new': new, 'ok': False,
                   'rolled_back': False, 'mode': 'fill' if create else 'simplify'}
            try:
                stt = os.stat(path)
                rec['size'] = stt.st_size
                wrote = apply_values(path, new, create=create)
                rec['ok'] = bool(wrote)
                if wrote:
                    done += 1
                else:
                    rec['reason'] = '未产生变化'
            except Exception as e:      # noqa: BLE001 - 单文件失败不影响其它文件
                rec['reason'] = '%s: %s' % (type(e).__name__, e)
                failed.append({'path': path, 'reason': rec['reason']})
            moves.append(rec)
            _set_state(st, processed=idx + 1, done=done, failed_count=len(failed),
                       current=os.path.basename(path))
            if time.time() - last_flush >= 1.0:
                journal['moves'] = list(moves)
                journal['done'] = done
                journal['failed'] = list(failed)
                _write_journal(journal)
                last_flush = time.time()
        journal['moves'] = moves
        journal['done'] = done
        journal['failed'] = failed
        journal['status'] = 'done' if not failed else ('partial' if done else 'failed')
        _write_journal(journal)
        _prune_journals()
        res = {'ok': not failed and done > 0, 'journal_id': jid, 'done': done,
               'failed': failed, 'skipped': skipped, 'total': len(valid)}
        if not res['ok'] and not failed and done == 0:
            res['error'] = '没有任何文件被修改'
        _set_state(st, status=journal['status'], phase='done', finished=time.time(),
                   done=done, failed_count=len(failed), processed=len(valid),
                   skipped_count=len(skipped), current='', result=res,
                   error=res.get('error', ''))
        return res


def start_batch(root, items, note=''):
    """异步启动一批标签修正；立即返回 journal_id，前端轮询 get_progress。"""
    st = _new_job('apply', total=len(items or []),
                  root=os.path.abspath(root) if root else '')
    t = threading.Thread(target=_run_batch, args=(root, items, note, st), daemon=True)
    t.start()
    return {'ok': True, 'started': True, 'journal_id': st['jid'],
            'total': len(items or []), 'jid': st['jid']}


def _run_batch(root, items, note, st):
    try:
        apply_batch(root, items, note=note, state=st)
    except Exception as e:                      # noqa: BLE001
        traceback.print_exc()
        msg = '标签修正失败：%s: %s' % (type(e).__name__, e)
        _set_state(st, status='failed', phase='done', finished=time.time(), error=msg,
                   result={'ok': False, 'done': 0, 'failed': [], 'skipped': [],
                           'error': msg})


def rollback(jid, state=None):
    """把该批已修正的标签写回原值；当前标签被别处改过则跳过该文件。"""
    with _LOCK:
        j = _load_journal(jid)
        if not j:
            raise ValueError('标签修正记录不存在')
        if j.get('rolled_back'):
            raise ValueError('该批标签修正已经回滚过')
        st = state
        moves = [m for m in (j.get('moves') or [])
                 if m.get('ok') and not m.get('rolled_back')]
        _set_state(st, phase='rolling_back', total=len(moves), processed=0)
        restored = 0
        skipped = []
        failed = []
        processed = 0
        last_flush = time.time()
        for m in moves:
            path = m.get('path', '')
            _set_state(st, current=os.path.basename(path))
            try:
                if not os.path.isfile(path):
                    skipped.append({'path': path, 'reason': '文件不存在'})
                else:
                    meta = id3.read_meta(path)
                    if all(str(meta.get(k, '') or '') == str(v) for k, v in (m.get('old') or {}).items()):
                        m['rolled_back'] = True      # 已经是原值，直接结清
                        restored += 1
                    elif not all(str(meta.get(k, '') or '') == str(v) for k, v in (m.get('new') or {}).items()):
                        skipped.append({'path': path, 'reason': '标签内容已被改动，未回滚'})
                    else:
                        apply_values(path, m.get('old') or {})
                        m['rolled_back'] = True
                        restored += 1
            except Exception as e:      # noqa: BLE001
                failed.append({'path': path, 'reason': '%s: %s' % (type(e).__name__, e)})
            processed += 1
            _set_state(st, processed=processed, restored=restored,
                       skipped_count=len(skipped), failed_count=len(failed))
            if time.time() - last_flush >= 1.0:
                j['restored'] = restored
                _write_journal(j)           # 已回滚的逐条标记落盘，中断后可续做
                last_flush = time.time()
        j['rolled_back'] = (not failed and all(
            (not mm.get('ok')) or mm.get('rolled_back') for mm in j.get('moves') or []))
        j['restored'] = restored
        _write_journal(j)
        res = {'ok': not failed, 'restored': restored,
                'skipped': skipped, 'failed': failed,
                'rolled_back': bool(j['rolled_back'])}
        _set_state(st, status=('done' if not failed else 'failed'), phase='done',
                   finished=time.time(), restored=restored, processed=processed,
                   skipped_count=len(skipped), failed_count=len(failed),
                   current='', result=res,
                   error=('' if not failed else '部分文件回滚失败'))
        return res


def start_rollback(jid):
    """异步启动回滚；立即返回，前端轮询 get_progress(jid)。"""
    with _PROGRESS_LOCK:
        cur = _PROGRESS.get(jid)
        if cur and cur.get('status') == 'running':
            raise ValueError('该批仍在处理中，请等它完成后再回滚')
    j = _load_journal(jid)
    if not j:
        raise ValueError('标签修正记录不存在')
    if j.get('rolled_back'):
        raise ValueError('该批标签修正已经回滚过')
    total = sum(1 for m in j.get('moves') or [] if m.get('ok') and not m.get('rolled_back'))
    st = _new_job('rollback', jid=jid, total=total, root=j.get('root', ''))
    _set_state(st, phase='rolling_back', total=total, processed=0)
    t = threading.Thread(target=_run_rollback, args=(jid, st), daemon=True)
    t.start()
    return {'ok': True, 'started': True, 'journal_id': jid, 'total': total, 'jid': jid}


def _run_rollback(jid, st):
    try:
        rollback(jid, state=st)
    except Exception as e:                      # noqa: BLE001
        traceback.print_exc()
        msg = '回滚失败：%s: %s' % (type(e).__name__, e)
        _set_state(st, status='failed', phase='done', finished=time.time(), error=msg,
                   result={'ok': False, 'error': msg})


def list_journals(limit=20):
    out = []
    try:
        fs = [os.path.join(TAG_JOURNALS, x) for x in os.listdir(TAG_JOURNALS)
              if x.endswith('.json')]
    except OSError:
        return out
    fs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for p in fs[:limit]:
        try:
            with open(p, 'r', encoding='utf-8') as f:
                j = json.load(f)
            status = j.get('status', '')
            out.append({
                'id': j.get('id', ''), 'created_str': j.get('created_str', ''),
                'root': j.get('root', ''), 'done': j.get('done', 0),
                'total': j.get('total') or len(j.get('moves') or []),
                'status': status,
                'running': status == 'running',
                'rolled_back': bool(j.get('rolled_back')),
                'restored': j.get('restored', 0),
                'kind': ('fill' if any(m.get('mode') == 'fill'
                                       for m in (j.get('moves') or [])) else 'fix'),
            })
        except Exception:
            continue
    return out
