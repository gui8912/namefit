# -*- coding: utf-8 -*-
"""EXIF / 图片元数据读取回归。测试用文件全部在临时目录现造，不依赖真实照片。"""
import os
import struct
import sys
import tempfile
import unittest

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from core import exif  # noqa: E402


def build_jpeg(endian='<', dt='2026:12:07 14:30:00', make='Canon', model='EOS R5'):
    """造一个只含 EXIF 段的最小 JPEG（没有图像数据，够解析用）。

    EXIF 规则：值 ≤4 字节时直接内联在条目里，>4 字节才写偏移。两条路径都要覆盖。
    """
    bo = b'II' if endian == '<' else b'MM'
    texts = {'make': make.encode('ascii') + b'\x00',
             'model': model.encode('ascii') + b'\x00',
             'dt': dt.encode('ascii') + b'\x00'}

    ifd0_off = 8
    ifd0_size = 2 + 4 * 12 + 4
    exif_off = ifd0_off + ifd0_size
    exif_size = 2 + 3 * 12 + 4
    data_off = exif_off + exif_size

    offs, blob, cur = {}, b'', data_off
    for key in ('make', 'model', 'dt'):
        b = texts[key]
        if len(b) > 4:                       # 内联的不占数据区
            offs[key] = cur
            blob += b
            cur += len(b)

    def a_entry(tag, key):
        b = texts[key]
        if len(b) <= 4:
            return (struct.pack(endian + 'HHI', tag, 2, len(b))
                    + b.ljust(4, b'\x00'))
        return struct.pack(endian + 'HHII', tag, 2, len(b), offs[key])

    def l_entry(tag, val):
        return struct.pack(endian + 'HHII', tag, 4, 1, val)

    ifd0 = struct.pack(endian + 'H', 4)
    ifd0 += a_entry(0x010F, 'make')            # Make
    ifd0 += a_entry(0x0110, 'model')           # Model
    ifd0 += a_entry(0x0132, 'dt')              # DateTime
    ifd0 += l_entry(0x8769, exif_off)          # Exif IFD 指针
    ifd0 += struct.pack(endian + 'I', 0)

    exif_ifd = struct.pack(endian + 'H', 3)
    # DateTimeOriginal 复用同一段文本：>4 字节时偏移指向已写入的 dt
    if len(texts['dt']) <= 4:
        exif_ifd += a_entry(0x9003, 'dt')
    else:
        exif_ifd += struct.pack(endian + 'HHII', 0x9003, 2, len(texts['dt']), offs['dt'])
    exif_ifd += l_entry(0xA002, 6000)          # PixelXDimension
    exif_ifd += l_entry(0xA003, 4000)          # PixelYDimension
    exif_ifd += struct.pack(endian + 'I', 0)

    tiff = (bo + struct.pack(endian + 'HI', 42, ifd0_off)
            + ifd0 + exif_ifd + blob)
    payload = b'Exif\x00\x00' + tiff
    seg = b'\xff\xe1' + struct.pack('>H', len(payload) + 2) + payload
    return b'\xff\xd8' + seg + b'\xff\xd9'


def build_png(w=800, h=600):
    return (b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR'
            + struct.pack('>II', w, h) + b'\x08\x02\x00\x00\x00')


def _tiff_bytes(dt='2026:12:07 14:30:00', make='Canon', model='EOS R5', w=4000, h=3000):
    """TIFF 结构（II 小端）：IFD0 放 Make/Model/DateTime/尺寸 + ExifIFD 指针。"""
    texts = {'make': make.encode() + b'\x00', 'model': model.encode() + b'\x00',
             'dt': dt.encode() + b'\x00'}
    ifd0_off = 8
    ifd0_size = 2 + 6 * 12 + 4
    exif_off = ifd0_off + ifd0_size
    exif_size = 2 + 1 * 12 + 4
    data_off = exif_off + exif_size
    offs, blob, cur = {}, b'', data_off
    for k in ('make', 'model', 'dt'):
        b = texts[k]
        if len(b) > 4:
            offs[k] = cur
            blob += b
            cur += len(b)

    def a(tag, key):
        b = texts[key]
        if len(b) <= 4:
            return struct.pack('<HHI', tag, 2, len(b)) + b.ljust(4, b'\x00')
        return struct.pack('<HHII', tag, 2, len(b), offs[key])

    def l(tag, val):
        return struct.pack('<HHII', tag, 4, 1, val)

    def short(tag, val):
        return struct.pack('<HHIHH', tag, 3, 1, val, 0)

    ifd0 = struct.pack('<H', 6)
    ifd0 += a(0x010F, 'make') + a(0x0110, 'model') + a(0x0132, 'dt')
    ifd0 += short(0x0100, w) + short(0x0101, h) + l(0x8769, exif_off)
    ifd0 += struct.pack('<I', 0)
    exif_ifd = struct.pack('<H', 1)
    if len(texts['dt']) <= 4:
        exif_ifd += a(0x9003, 'dt')
    else:
        exif_ifd += struct.pack('<HHII', 0x9003, 2, len(texts['dt']), offs['dt'])
    exif_ifd += struct.pack('<I', 0)
    return b'II' + struct.pack('<HI', 42, ifd0_off) + ifd0 + exif_ifd + blob


def _riff_chunk(fourcc, payload):
    pad = b'\x00' if len(payload) & 1 else b''
    return fourcc + struct.pack('<I', len(payload)) + payload + pad


def build_webp(w=800, h=600, with_exif=True, kind='VP8X'):
    if kind == 'VP8L':
        bits = ((w - 1) & 0x3FFF) | (((h - 1) & 0x3FFF) << 14)
        chunks = _riff_chunk(b'VP8L', b'\x2f' + struct.pack('<I', bits) + b'\x00' * 8)
    elif kind == 'VP8 ':
        chunks = _riff_chunk(b'VP8 ', b'\x30\x01\x00\x9d\x01\x2a'
                             + struct.pack('<HH', w, h) + b'\x00' * 8)
    else:
        vp8x = b'\x00' * 4 + (w - 1).to_bytes(3, 'little') + (h - 1).to_bytes(3, 'little')
        chunks = _riff_chunk(b'VP8X', vp8x)
    if with_exif:
        chunks += _riff_chunk(b'EXIF', b'Exif\x00\x00' + _tiff_bytes())
    return b'RIFF' + struct.pack('<I', 4 + len(chunks)) + b'WEBP' + chunks


def _box(typ, payload):
    return struct.pack('>I', len(payload) + 8) + typ + payload


def _fullbox(typ, ver, flags, payload):
    return _box(typ, bytes([ver]) + flags.to_bytes(3, 'big') + payload)


def _heif_infe(item_id, itype):
    name = b'\x00'
    return _fullbox(b'infe', 2, 0, struct.pack('>HH', item_id, 0) + itype + name)


def build_heic(w=4000, h=3000, item_id=1, exif_item=2):
    ftyp = _box(b'ftyp', b'heic\x00\x00\x00\x00mif1heic')
    exif_payload = struct.pack('>I', 0) + b'Exif\x00\x00' + _tiff_bytes(w=w, h=h)

    def make_meta(exif_off):
        pitm = _fullbox(b'pitm', 0, 0, struct.pack('>H', item_id))
        iinf = _fullbox(b'iinf', 0, 0, struct.pack('>H', 2) +
                        _heif_infe(item_id, b'hvc1') + _heif_infe(exif_item, b'Exif'))
        # item_ID(2) data_ref(2) extent_count(2) offset(4) len(4)
        iloc_items = (struct.pack('>HHHII', item_id, 0, 1, 0, 0) +
                      struct.pack('>HHHII', exif_item, 0, 1, exif_off, len(exif_payload)))
        iloc = _fullbox(b'iloc', 0, 0, bytes([0x44, 0x00]) + struct.pack('>H', 2) + iloc_items)
        ispe = _fullbox(b'ispe', 0, 0, struct.pack('>II', w, h))
        ipco = _box(b'ipco', ispe)
        ipma = _fullbox(b'ipma', 0, 0, struct.pack('>IHBB', 1, item_id, 1, 0x81))
        iprp = _box(b'iprp', ipco + ipma)
        return _fullbox(b'meta', 0, 0, pitm + iinf + iloc + iprp)

    meta = make_meta(0)
    exif_off = len(ftyp) + len(meta) + 8        # mdat 的 8 字节头之后
    meta = make_meta(exif_off)
    assert len(make_meta(0)) == len(meta)
    return ftyp + meta + _box(b'mdat', exif_payload)


class ExifTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='namefit_exif_')

    def _write(self, data, name='t.jpg'):
        p = os.path.join(self.dir, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def test_jpeg_little_endian(self):
        m = exif.read_meta(self._write(build_jpeg('<')))
        self.assertEqual(m.get('make'), 'Canon')
        self.assertEqual(m.get('model'), 'EOS R5')
        self.assertEqual(m.get('datetime_original'), '2026:12:07 14:30:00')
        self.assertEqual(m.get('width'), 6000)
        self.assertEqual(m.get('height'), 4000)

    def test_jpeg_big_endian(self):
        m = exif.read_meta(self._write(build_jpeg('>', dt='2025:01:02 03:04:05',
                                                  make='NIKON', model='Z6')))
        self.assertEqual(m.get('make'), 'NIKON')
        self.assertEqual(m.get('model'), 'Z6')
        self.assertEqual(m.get('datetime_original'), '2025:01:02 03:04:05')

    def test_png_size_only(self):
        m = exif.read_meta(self._write(build_png(1024, 768), 'a.png'))
        self.assertEqual((m.get('width'), m.get('height')), (1024, 768))
        self.assertNotIn('datetime_original', m)

    def test_garbage_returns_empty(self):
        # 损坏文件不能让整次扫描崩掉
        for data in (b'', b'\xff\xd8', b'\xff\xd8\xff\xe1\x00\x05ab', b'not a image'):
            self.assertEqual(exif.read_meta(self._write(data, 'bad.jpg')), {})
        self.assertEqual(exif.read_meta(os.path.join(self.dir, 'missing.jpg')), {})


    def test_tiff_file(self):
        m = exif.read_meta(self._write(_tiff_bytes(), 'a.tif'))
        self.assertEqual(m.get('make'), 'Canon')
        self.assertEqual(m.get('model'), 'EOS R5')
        self.assertEqual(m.get('datetime_original'), '2026:12:07 14:30:00')
        self.assertEqual((m.get('width'), m.get('height')), (4000, 3000))

    def test_webp_variants(self):
        m = exif.read_meta(self._write(build_webp(800, 600), 'a.webp'))
        self.assertEqual((m.get('width'), m.get('height')), (800, 600))
        self.assertEqual(m.get('datetime_original'), '2026:12:07 14:30:00')
        self.assertEqual(m.get('make'), 'Canon')
        # 没有 EXIF 的 VP8L / VP8 也能取到尺寸
        m2 = exif.read_meta(self._write(build_webp(320, 240, False, 'VP8L'), 'b.webp'))
        self.assertEqual((m2.get('width'), m2.get('height')), (320, 240))
        self.assertNotIn('datetime_original', m2)
        m3 = exif.read_meta(self._write(build_webp(1280, 720, False, 'VP8 '), 'c.webp'))
        self.assertEqual((m3.get('width'), m3.get('height')), (1280, 720))

    def test_heic_meta_and_exif(self):
        m = exif.read_meta(self._write(build_heic(), 'a.heic'))
        self.assertEqual((m.get('width'), m.get('height')), (4000, 3000))
        self.assertEqual(m.get('datetime_original'), '2026:12:07 14:30:00')
        self.assertEqual(m.get('make'), 'Canon')
        # 损坏/截断的 HEIC 不能抛异常
        bad = build_heic()[:40]
        self.assertIsInstance(exif.read_meta(self._write(bad, 'b.heic')), dict)

    def test_time_from_filename(self):
        import time as _time
        tf = exif.time_from_filename
        self.assertEqual(tf('IMG_20240501_081530.jpg'), '2024-05-01 08:15:30')
        self.assertEqual(tf('PXL_20240501_081530123.jpg'), '2024-05-01 08:15:30')
        self.assertEqual(tf('微信图片_20231201120000.jpg'), '2023-12-01 12:00:00')
        self.assertEqual(tf('Screenshot_2024-05-01-14-30-00.png'), '2024-05-01 14:30:00')
        self.assertEqual(tf('Screenshot_20240501-143000.png'), '2024-05-01 14:30:00')
        self.assertEqual(tf('2026-05-01_081530.jpg'), '2026-05-01 08:15:30')
        # 时间戳按本机时区还原，换算回秒应等于原值
        got = tf('mmexport1558917077388.jpg')
        self.assertRegex(got, r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
        self.assertEqual(int(_time.mktime(_time.strptime(got, '%Y-%m-%d %H:%M:%S'))), 1558917077)
        self.assertEqual(tf('wx_camera_1515853684028.jpg'),
                         _time.strftime('%Y-%m-%d %H:%M:%S', _time.localtime(1515853684)))
        # 认不出 / 非法日期一律空串，交给 mtime 兜底
        for bad in ('DSC_0001.jpg', 'IMG_0001.jpg', '2026-99-99_081530.jpg',
                    'mmexport123.jpg', '报告.docx', ''):
            self.assertEqual(tf(bad), '', bad)

    def test_normalize_exif_time(self):
        self.assertEqual(exif.normalize_exif_time('2026:12:07 14:30:00'),
                         '2026-12-07 14:30:00')
        self.assertEqual(exif.normalize_exif_time('2026-12-07 14:30:00'),
                         '2026-12-07 14:30:00')
        self.assertEqual(exif.normalize_exif_time(''), '')
        self.assertEqual(exif.normalize_exif_time('0000:00:00 00:00:00'), '')
        self.assertEqual(exif.normalize_exif_time('bad'), '')


if __name__ == '__main__':
    unittest.main()
