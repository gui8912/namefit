# -*- coding: utf-8 -*-
"""JPEG / PNG / TIFF / WebP / HEIC 的轻量元数据读取（纯标准库，不依赖 Pillow）。

只取重命名要用的几项：拍摄时间、相机厂商与型号、像素尺寸。
不做写入、不解析缩略图、不碰 GPS。认不出的格式返回空字典，
调用方回退到文件修改时间即可，不会因为读不到元数据而失败。

EXIF 结构提示（便于日后维护）：
    JPEG: FFD8 ... FFE1 [len] "Exif\\0\\0" TIFF头 ...
    TIFF头: "II"/"MM" + 0x2A + IFD0偏移
    IFD: 条目数(2) + N*(tag 2 / type 2 / count 4 / 值或偏移 4) + 下一个IFD偏移(4)
"""
import datetime
import os
import re
import struct

# ---- 用到的 tag ----
TAG_MAKE = 0x010F
TAG_MODEL = 0x0110
TAG_DATETIME = 0x0132
TAG_EXIF_IFD = 0x8769
TAG_DT_ORIGINAL = 0x9003
TAG_DT_DIGITIZED = 0x9004
TAG_PIXEL_X = 0xA002
TAG_PIXEL_Y = 0xA003
TAG_IMAGE_WIDTH = 0x0100
TAG_IMAGE_LENGTH = 0x0101

# type -> 单元素字节数
_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}

# 防御：损坏/恶意文件可能给出天文数字的条目数
_MAX_ENTRIES = 512
_MAX_READ = 64 * 1024 * 1024   # 只读文件头，最多 64MB，避免把整张大图吞进内存


def _decode(b):
    """EXIF 文本可能是 UTF-8、ASCII 或未标编码的本地码，逐级降级，永不抛错。"""
    raw = b.split(b'\x00', 1)[0]
    for enc in ('utf-8', 'gbk', 'latin-1'):
        try:
            return raw.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return ''


def _pick(endian, raw, typ, count):
    """把某条目的原始字节解成 Python 值。只处理标量与 ASCII，其它一律忽略。"""
    if typ == 2:                                    # ASCII
        return _decode(raw)
    size = _TYPE_SIZE.get(typ)
    if not size or count <= 0 or count > _MAX_ENTRIES:
        return None
    fmt = {1: 'B', 3: 'H', 4: 'I', 6: 'b', 8: 'h', 9: 'i'}.get(typ)
    if not fmt:
        return None                                 # RATIONAL 等用不到，跳过
    need = size * count
    if len(raw) < need:
        return None
    vals = struct.unpack(endian + fmt * count, raw[:need])
    return vals[0] if count == 1 else vals


def _read_ifd(data, endian, offset, out, tags):
    """读一个 IFD，把关心的 tag 收进 out。返回 Exif 子 IFD 的偏移（有就返回）。"""
    if offset <= 0 or offset + 2 > len(data):
        return None
    count = struct.unpack(endian + 'H', data[offset:offset + 2])[0]
    if count > _MAX_ENTRIES:
        return None
    base = offset + 2
    exif_ptr = None
    for i in range(count):
        p = base + i * 12
        if p + 12 > len(data):
            break
        tag, typ, cnt = struct.unpack(endian + 'HHI', data[p:p + 8])
        raw4 = data[p + 8:p + 12]
        if tag not in tags:
            continue
        size = _TYPE_SIZE.get(typ, 1) * cnt
        if size <= 4:
            raw = raw4[:size]
        else:
            off = struct.unpack(endian + 'I', raw4)[0]
            if off <= 0 or off + size > len(data):
                continue
            raw = data[off:off + size]
        if tag == TAG_EXIF_IFD:
            exif_ptr = struct.unpack(endian + 'I', raw4)[0]
            continue
        val = _pick(endian, raw, typ, cnt)
        if val not in (None, ''):
            out[tags[tag]] = val
    return exif_ptr


def _parse_tiff(tiff):
    """解析 TIFF 结构（EXIF 段去掉 'Exif\\0\\0' 之后的部分）。"""
    if len(tiff) < 8:
        return {}
    bo = tiff[:2]
    if bo == b'II':
        endian = '<'
    elif bo == b'MM':
        endian = '>'
    else:
        return {}
    magic, ifd0 = struct.unpack(endian + 'HI', tiff[2:8])
    if magic != 42:
        return {}
    ifd0_tags = {TAG_MAKE: 'make', TAG_MODEL: 'model', TAG_DATETIME: 'datetime',
                 TAG_EXIF_IFD: '_exif',
                 TAG_IMAGE_WIDTH: 'width', TAG_IMAGE_LENGTH: 'height'}
    exif_tags = {TAG_DT_ORIGINAL: 'datetime_original',
                 TAG_DT_DIGITIZED: 'datetime_digitized',
                 TAG_PIXEL_X: 'width', TAG_PIXEL_Y: 'height'}
    out = {}
    exif_ptr = _read_ifd(tiff, endian, ifd0, out, ifd0_tags)
    if exif_ptr:
        _read_ifd(tiff, endian, exif_ptr, out, exif_tags)
    return out


def _jpeg_exif(f):
    """从 JPEG 里找 APP1 Exif 段。找不到返回 None。"""
    if f.read(2) != b'\xff\xd8':
        return None
    while True:
        b = f.read(1)
        if not b:
            return None
        if b != b'\xff':
            continue                                  # 填充字节，继续找标记
        marker = f.read(1)
        while marker == b'\xff':                      # 允许连续 0xFF 填充
            marker = f.read(1)
        if not marker:
            return None
        m = marker[0]
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:    # 无长度的标记
            continue
        if m == 0xD9:                                 # EOI
            return None
        ln = f.read(2)
        if len(ln) < 2:
            return None
        seglen = struct.unpack('>H', ln)[0]
        if seglen < 2:
            return None
        if m == 0xE1:                                 # APP1
            head = f.read(6)
            if head == b'Exif\x00\x00':
                body = f.read(seglen - 8)
                return _parse_tiff(body)
            f.seek(seglen - 8, 1)
        else:
            f.seek(seglen - 2, 1)


def _png_size(f):
    """PNG：IHDR 里的宽高。没有拍摄时间，只用于显示尺寸。"""
    if f.read(8) != b'\x89PNG\r\n\x1a\n':
        return None
    chunk = f.read(8)
    if len(chunk) < 8 or chunk[4:8] != b'IHDR':
        return None
    w, h = struct.unpack('>II', f.read(8))
    return {'width': w, 'height': h}


# ============================================================
# WebP：RIFF 容器（VP8X / VP8 / VP8L 取尺寸，EXIF 块取拍摄信息）
# ============================================================

def _webp_meta(data):
    if len(data) < 12 or data[:4] != b'RIFF' or data[8:12] != b'WEBP':
        return {}
    out = {}
    exif_chunk = None
    pos = 12
    total = len(data)
    while pos + 8 <= total:
        fourcc = data[pos:pos + 4]
        size = struct.unpack('<I', data[pos + 4:pos + 8])[0]
        start = pos + 8
        end = start + size
        if end > total or end < start:
            break
        if fourcc == b'VP8X' and size >= 10:
            w = int.from_bytes(data[start + 4:start + 7], 'little') + 1
            h = int.from_bytes(data[start + 7:start + 10], 'little') + 1
            out['width'], out['height'] = w, h
        elif fourcc == b'VP8 ' and size >= 10 and 'width' not in out:
            if data[start + 3:start + 6] == b'\x9d\x01\x2a':
                w = struct.unpack('<H', data[start + 6:start + 8])[0] & 0x3FFF
                h = struct.unpack('<H', data[start + 8:start + 10])[0] & 0x3FFF
                if w and h:
                    out['width'], out['height'] = w, h
        elif fourcc == b'VP8L' and size >= 5 and 'width' not in out:
            if data[start] == 0x2F:
                bits = struct.unpack('<I', data[start + 1:start + 5])[0]
                out['width'] = (bits & 0x3FFF) + 1
                out['height'] = ((bits >> 14) & 0x3FFF) + 1
        elif fourcc == b'EXIF' and exif_chunk is None:
            exif_chunk = data[start:end]
        pos = end + (size & 1)
    if exif_chunk:
        seg = exif_chunk[6:] if exif_chunk[:6] == b'Exif\x00\x00' else exif_chunk
        for k, v in _parse_tiff(seg).items():
            out.setdefault(k, v)            # 容器尺寸优先，EXIF 只补时间/机型
    return out


# ============================================================
# HEIC / HEIF：ISO BMFF，从 meta 的 iinf/iloc 找 Exif 数据项，
# 从 iprp(ipco ispe + ipma) 取主图尺寸
# ============================================================

def _bmff_boxes(data, start, end):
    pos = start
    while pos + 8 <= end:
        size = struct.unpack('>I', data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        hdr = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack('>Q', data[pos + 8:pos + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            break
        yield typ, pos + hdr, pos + size, pos
        pos += size


def _u_be(data, pos, n):
    if n <= 0 or pos < 0 or pos + n > len(data):
        return 0
    return int.from_bytes(data[pos:pos + n], 'big')


def _heif_locations(data, start, end, target):
    """从 iloc 里取某 item 的 (文件偏移, 长度) 列表。只做 construction_method=0。"""
    if start + 6 > end:
        return []
    ver = data[start]
    b0, b1 = data[start + 4], data[start + 5]
    off_size = (b0 >> 4) & 0xF
    len_size = b0 & 0xF
    base_size = (b1 >> 4) & 0xF
    idx_size = (b1 & 0xF) if ver in (1, 2) else 0
    q = start + 6
    if ver < 2:
        count = _u_be(data, q, 2); q += 2
    else:
        count = _u_be(data, q, 4); q += 4
    res = []
    for _ in range(min(count, 4096)):
        iid = _u_be(data, q, 4 if ver >= 2 else 2)
        q += 4 if ver >= 2 else 2
        method = 0
        if ver in (1, 2):
            method = _u_be(data, q, 2) & 0xF
            q += 2
        q += 2                                  # data_reference_index
        base = _u_be(data, q, base_size); q += base_size
        ecount = _u_be(data, q, 2); q += 2
        for _ in range(min(ecount, 256)):
            if idx_size:
                q += idx_size
            off = _u_be(data, q, off_size); q += off_size
            ln = _u_be(data, q, len_size); q += len_size
            if iid == target and method == 0:
                res.append((base + off, ln))
        if q > end:
            break
    return res


def _heif_exif_tiff(payload):
    """Exif 数据项：前 4 字节是到 TIFF 头的偏移（各家写法有出入，多候选尝试）。"""
    if len(payload) < 8:
        return {}
    try:
        off = struct.unpack('>I', payload[:4])[0]
    except struct.error:
        return {}
    for cand in (4 + off, off, 4, 10):
        if cand < 0 or cand + 8 > len(payload):
            continue
        seg = payload[cand:]
        if seg[:6] == b'Exif\x00\x00':
            seg = seg[6:]
        if seg[:2] not in (b'II', b'MM'):
            continue
        parsed = _parse_tiff(seg)
        if parsed:
            return parsed
    i = payload.find(b'Exif\x00\x00')
    if i >= 0:
        return _parse_tiff(payload[i + 6:])
    for magic in (b'II*\x00', b'MM\x00*'):
        i = payload.find(magic)
        if i >= 0:
            return _parse_tiff(payload[i:])
    return {}


def _heif_dims(data, start, end, primary_id):
    props = []
    ipma = None
    for typ, cs, ce, _ in _bmff_boxes(data, start, end):
        if typ == b'ipco':
            for t2, p2, e2, _ in _bmff_boxes(data, cs, ce):
                props.append((t2, p2, e2))
        elif typ == b'ipma':
            ipma = (cs, ce)
    if not props:
        return {}
    assoc = []
    if ipma and ipma[0] + 8 <= ipma[1]:
        s, e = ipma
        ver = data[s]
        q = s + 8
        count = struct.unpack('>I', data[s + 4:s + 8])[0]
        for _ in range(min(count, 1024)):
            if q + 2 > e:
                break
            iid = _u_be(data, q, 4 if ver >= 1 else 2)
            q += 4 if ver >= 1 else 2
            if q >= e:
                break
            ac = data[q]; q += 1
            for _ in range(ac):
                if q + (2 if ver >= 1 else 1) > e:
                    break
                if ver >= 1:
                    idx = _u_be(data, q, 2) & 0x7FFF; q += 2
                else:
                    idx = data[q] & 0x7F; q += 1
                if primary_id is not None and iid == primary_id and 1 <= idx <= len(props):
                    assoc.append(props[idx - 1])
    chosen = None
    for pr in assoc:
        if pr[0] == b'ispe':
            chosen = pr
            break
    if chosen is None:
        for pr in props:
            if pr[0] == b'ispe':
                chosen = pr
                break
    if chosen and chosen[2] - chosen[1] >= 12:
        w, h = struct.unpack('>II', data[chosen[1] + 4:chosen[1] + 12])
        if w and h:
            return {'width': w, 'height': h}
    return {}


def _heif_meta(data):
    total = len(data)
    meta = None
    for typ, ps, pe, _pos in _bmff_boxes(data, 0, total):
        if typ == b'meta':
            meta = (ps, pe)
            break
        if typ == b'mdat':
            break
    if not meta or meta[0] + 4 > meta[1]:
        return {}
    body = meta[0] + 4                      # meta 是 FullBox
    iinf = iloc = iprp = None
    pitm_id = None
    for typ, ps, pe, _pos in _bmff_boxes(data, body, meta[1]):
        if typ == b'pitm' and ps + 6 <= pe:
            pitm_id = _u_be(data, ps + 4, 4 if data[ps] >= 1 else 2)
        elif typ == b'iinf':
            iinf = (ps, pe)
        elif typ == b'iloc':
            iloc = (ps, pe)
        elif typ == b'iprp':
            iprp = (ps, pe)
    out = {}
    if iprp:
        out.update(_heif_dims(data, iprp[0], iprp[1], pitm_id))
    exif_id = None
    if iinf and iinf[0] + 6 <= iinf[1]:
        ps, pe = iinf
        ver = data[ps]
        header = 6 if ver == 0 else 8
        for typ, cs, ce, _ in _bmff_boxes(data, ps + header, pe):
            if typ != b'infe' or cs + 8 > ce:
                continue
            iver = data[cs]
            id_size = 4 if iver >= 3 else 2
            p = cs + 4
            item_id = _u_be(data, p, id_size)
            p += id_size + 2                # item_protection_index
            if data[p:p + 4] == b'Exif' and exif_id is None:
                exif_id = item_id
    if exif_id is not None and iloc:
        payload = b''
        for off, ln in _heif_locations(data, iloc[0], iloc[1], exif_id):
            if off < 0 or ln <= 0 or off + ln > total:
                continue
            payload += data[off:off + ln]
        if payload:
            for k, v in _heif_exif_tiff(payload).items():
                out.setdefault(k, v)
    return out


def read_meta(path):
    """
    读取图片元数据。返回 dict，可能含：
        datetime_original / datetime_digitized / datetime（EXIF 原文，如 2026:12:07 14:30:00）
        make / model / width / height
    读不到就返回 {}（调用方用文件时间兜底），任何异常都吞掉并返回 {}。
    """
    try:
        if not os.path.isfile(path):
            return {}
        with open(path, 'rb') as f:
            head = f.read(16)
            f.seek(0)
            if head[:2] == b'\xff\xd8':
                return _jpeg_exif(f) or {}
            if head[:8] == b'\x89PNG\r\n\x1a\n':
                return _png_size(f) or {}
            if head[:2] in (b'II', b'MM'):
                return _parse_tiff(f.read(_MAX_READ))           # TIFF：本身就是 TIFF 头
            if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
                return _webp_meta(f.read(_MAX_READ)) or {}
            if head[4:8] == b'ftyp':
                return _heif_meta(f.read(_MAX_READ)) or {}
            return {}
    except (OSError, struct.error, ValueError, IndexError):
        return {}


def normalize_exif_time(s):
    """把 EXIF 的 '2026:12:07 14:30:00' 转成 '2026-12-07 14:30:00'。

    已是 '-' 分隔的原样返回；全零或格式不对返回空串，让调用方回退文件时间。
    """
    s = str(s or '').strip()
    if len(s) < 19:
        return ''
    if s[4] not in ':-' or s[7] not in ':-':
        return ''
    out = s[:4] + '-' + s[5:7] + '-' + s[8:10] + s[10:19]
    # 相机没设时间时 EXIF 里常写全零，这种不能当拍摄时间用
    if out[:4] == '0000' or out[5:7] == '00' or out[8:10] == '00':
        return ''
    return out


# ============================================================
# 文件名时间识别：微信导出 / 截图 / 手机相机常把时间写在文件名里，
# 且这些文件（尤其微信）通常没有 EXIF，光靠文件修改时间会全乱。
# 只做保守匹配，格式不认识就返回空串，让调用方回退到文件时间。
# ============================================================

_EPOCH_PREFIX_RE = re.compile(r'(?:mmexport|wx_camera|microMsg)[._\-]?(\d{13}|\d{10})(?!\d)', re.I)
_EPOCH_BARE_RE = re.compile(r'^(\d{13})(?:[_\-.]|$)')
_WECHAT_CN_RE = re.compile(r'微信图片[_\-]?(\d{14})(?!\d)')
_PREFIX_DT_RE = re.compile(
    r'(?:^|[._\-])(?:IMG|VID|PXL|MVIMG|PANO|BURST|petal|SVID)[_\-]?(\d{8})[_\-](\d{6})\d{0,4}(?!\d)',
    re.I)
_SCREEN_COMPACT_RE = re.compile(
    r'(?:Screenshot|Screen[ _]?Shot|屏幕截图|截屏)[ _\-]*(\d{8})[_\-](\d{6})(?!\d)', re.I)
_SCREEN_SEP_RE = re.compile(
    r'(?:Screenshot|Screen[ _]?Shot|屏幕截图|截屏)[ _\-]*(\d{4})[-_.](\d{2})[-_.](\d{2})'
    r'[ _T\-](\d{2})[-_.:]?(\d{2})(?:[-_.:]?(\d{2}))?', re.I)
_ISO_DT_RE = re.compile(
    r'(?:^|[ _\-.\[(])(\d{4})[-_.](\d{2})[-_.](\d{2})'
    r'[ _T\-](\d{2})[-_.:]?(\d{2})(?:[-_.:]?(\d{2}))?')


def _dt_text(y, mo, d, h='0', mi='0', s='0'):
    try:
        y, mo, d = int(y), int(mo), int(d)
        h, mi, s = int(h or 0), int(mi or 0), int(s or 0)
        if not (1990 <= y <= 2100):
            return ''
        dt = datetime.datetime(y, mo, d, h, mi, s)
    except (TypeError, ValueError):
        return ''
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def _epoch_text(digits):
    """10/13 位 Unix 时间戳 → 本地时间字符串；13 位取前 10 位（秒）。"""
    sec = int(digits[:10])
    if not (86400 <= sec <= 4102444800):      # 1970-01-02 ~ 2100 年
        return ''
    try:
        dt = datetime.datetime.fromtimestamp(sec)
    except (OverflowError, OSError, ValueError):
        return ''
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def time_from_filename(name):
    """从文件名提取拍摄/导出时间（'YYYY-MM-DD HH:MM:SS'），认不出返回空串。

    支持：mmexport/wx_camera/microMsg + 时间戳、纯 13 位时间戳、
    微信图片_YYYYMMDDHHMMSS、IMG_/VID_/PXL_/petal_ 等 Android 相机、
    Screenshot / 屏幕截图、通用 YYYY-MM-DD_HHMMSS 形式。
    """
    stem = os.path.splitext(os.path.basename(str(name or '')))[0]
    if not stem:
        return ''

    m = _EPOCH_PREFIX_RE.search(stem) or _EPOCH_BARE_RE.search(stem)
    if m:
        return _epoch_text(m.group(1))

    m = _WECHAT_CN_RE.search(stem)
    if m:
        d = m.group(1)
        return _dt_text(d[:4], d[4:6], d[6:8], d[8:10], d[10:12], d[12:14])

    m = _PREFIX_DT_RE.search(stem)
    if m:
        d, t = m.group(1), m.group(2)
        return _dt_text(d[:4], d[4:6], d[6:8], t[:2], t[2:4], t[4:6])

    m = _SCREEN_COMPACT_RE.search(stem)
    if m:
        d, t = m.group(1), m.group(2)
        return _dt_text(d[:4], d[4:6], d[6:8], t[:2], t[2:4], t[4:6])

    m = _SCREEN_SEP_RE.search(stem)
    if m:
        return _dt_text(*m.groups())

    m = _ISO_DT_RE.search(stem)
    if m:
        return _dt_text(*m.groups())

    return ''
