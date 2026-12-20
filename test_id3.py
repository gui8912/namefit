# -*- coding: utf-8 -*-
"""ID3v2 / FLAC 标签读取回归。测试文件现造，不依赖真实音频。"""
import os
import struct
import sys
import tempfile
import unittest

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from core import id3  # noqa: E402


def _syncsafe_encode(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def _frame_v23(fid, text, enc=3):
    body = bytes([enc]) + text.encode('utf-8')
    return fid.encode('ascii') + struct.pack('>I', len(body)) + b'\x00\x00' + body


def _frame_v24(fid, text, enc=3):
    body = bytes([enc]) + text.encode('utf-8')
    return fid.encode('ascii') + _syncsafe_encode(len(body)) + b'\x00\x00' + body


def build_id3(ver=3, frames=()):
    body = b''.join(frames)
    return b'ID3' + bytes([ver, 0, 0]) + _syncsafe_encode(len(body)) + body


def build_flac(entries):
    vendor = b'namefit-test'
    data = struct.pack('<I', len(vendor)) + vendor
    data += struct.pack('<I', len(entries))
    for k, v in entries:
        item = k.encode('ascii') + b'=' + v.encode('utf-8')
        data += struct.pack('<I', len(item)) + item
    header = bytes([0x84]) + len(data).to_bytes(3, 'big')   # last block + VORBIS_COMMENT
    return b'fLaC' + header + data


def _ogg_page(payload, header_type=0, seq=0):
    segs = []
    n = len(payload)
    while n >= 255:
        segs.append(255)
        n -= 255
    segs.append(n)
    hdr = (b'OggS' + bytes([0, header_type]) + struct.pack('<qII', 0, 12345, seq)
           + b'\x00\x00\x00\x00' + bytes([len(segs)]) + bytes(segs))
    return hdr + payload


def build_ogg(comments=(), opus=False):
    vendor = b'namefit-test'
    data = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(comments))
    for k, v in comments:
        item = k.encode('ascii') + b'=' + v.encode('utf-8')
        data += struct.pack('<I', len(item)) + item
    if opus:
        p0, p1 = b'OpusHead' + b'\x00' * 11, b'OpusTags' + data
    else:
        p0, p1 = b'\x01vorbis' + b'\x00' * 23, b'\x03vorbis' + data
    return _ogg_page(p0, 0x02, 0) + _ogg_page(p1, 0, 1)


def _riff_chunk(tag, payload):
    pad = b'\x00' if len(payload) & 1 else b''
    return tag + struct.pack('<I', len(payload)) + payload + pad


def build_wav(info=(), id3_data=b''):
    body = b'WAVE'
    if info:
        info_payload = b'INFO'
        for tag, text in info:
            tag_b = tag.encode('ascii') if isinstance(tag, str) else tag
            info_payload += _riff_chunk(tag_b, text.encode('utf-8') + b'\x00')
        body += _riff_chunk(b'LIST', info_payload)
    if id3_data:
        body += _riff_chunk(b'id3 ', id3_data)
    body += _riff_chunk(b'data', b'\x00' * 64)
    return b'RIFF' + struct.pack('<I', len(body)) + body


class Id3Test(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='namefit_id3_')

    def _write(self, data, name='a.mp3'):
        p = os.path.join(self.dir, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def test_id3v23_utf8(self):
        data = build_id3(3, [
            _frame_v23('TIT2', '病历摘要'),
            _frame_v23('TPE1', '张三'),
            _frame_v23('TALB', '2026 培训'),
            _frame_v23('TRCK', '3/12'),
            _frame_v23('TYER', '2026'),
        ])
        m = id3.read_meta(self._write(data))
        self.assertEqual(m.get('title'), '病历摘要')
        self.assertEqual(m.get('artist'), '张三')
        self.assertEqual(m.get('album'), '2026 培训')
        self.assertEqual(m.get('track'), '3/12')
        self.assertEqual(m.get('year'), '2026')

    def test_id3v24_syncsafe_frame_size(self):
        # v2.4 的帧长度也是 syncsafe，长度 > 127 时最容易露馅
        long_title = '很长的标题' + '0' * 100
        data = build_id3(4, [_frame_v24('TIT2', long_title), _frame_v24('TPE1', '李四')])
        m = id3.read_meta(self._write(data))
        self.assertEqual(m.get('title'), long_title)
        self.assertEqual(m.get('artist'), '李四')

    def test_id3v23_utf16_with_bom(self):
        text = '报告'
        body = b'\x01' + b'\xff\xfe' + text.encode('utf-16-le')
        frame = b'TIT2' + struct.pack('>I', len(body)) + b'\x00\x00' + body
        data = build_id3(3, [frame])
        self.assertEqual(id3.read_meta(self._write(data)).get('title'), '报告')

    def test_flac_vorbis_comment(self):
        data = build_flac([('TITLE', '夜曲'), ('ARTIST', '周杰伦'),
                           ('ALBUM', '十一月的萧邦'), ('TRACKNUMBER', '1'),
                           ('DATE', '2005-11-01')])
        m = id3.read_meta(self._write(data, 'a.flac'))
        self.assertEqual(m.get('title'), '夜曲')
        self.assertEqual(m.get('artist'), '周杰伦')
        self.assertEqual(m.get('album'), '十一月的萧邦')
        self.assertEqual(m.get('track'), '1')
        self.assertEqual(m.get('year'), '2005-11-01')

    def test_ogg_vorbis_and_opus(self):
        ogg = build_ogg([('TITLE', '夜曲'), ('ARTIST', '周杰伦'),
                         ('ALBUM', '十一月的萧邦'), ('TRACKNUMBER', '3')])
        m = id3.read_meta(self._write(ogg, 'a.ogg'))
        self.assertEqual((m.get('title'), m.get('artist'), m.get('album'), m.get('track')),
                         ('夜曲', '周杰伦', '十一月的萧邦', '3'))
        opus = build_ogg([('TITLE', '稻香'), ('ARTIST', '周杰伦')], opus=True)
        m2 = id3.read_meta(self._write(opus, 'b.opus'))
        self.assertEqual((m2.get('title'), m2.get('artist')), ('稻香', '周杰伦'))

    def test_wav_list_info_and_id3_chunk(self):
        wav = build_wav([(b'INAM', '旧标题'), (b'IART', '张三'), (b'IPRD', '专辑'),
                         (b'ICRD', '2026'), (b'IGNR', '流行'), (b'ITRK', '4')])
        m = id3.read_meta(self._write(wav, 'a.wav'))
        self.assertEqual((m.get('title'), m.get('artist'), m.get('album'),
                          m.get('year'), m.get('genre'), m.get('track')),
                         ('旧标题', '张三', '专辑', '2026', '流行', '4'))
        # 带 id3 块：ID3 比 LIST/INFO 更全，同名字段以 ID3 为准
        raw = build_id3(3, [_frame_v23('TIT2', 'ID3标题'), _frame_v23('TPE1', '李四'),
                            _frame_v23('TRCK', '2/10')])
        wav2 = build_wav([(b'INAM', 'LIST标题'), (b'IPRD', 'LIST专辑')], raw)
        m2 = id3.read_meta(self._write(wav2, 'b.wav'))
        self.assertEqual((m2.get('title'), m2.get('artist'), m2.get('album'), m2.get('track')),
                         ('ID3标题', '李四', 'LIST专辑', '2/10'))

    def test_garbage_and_missing(self):
        for data in (b'', b'ID3', b'ID3\x03\x00\x00\xff\xff\xff\xff', b'fLaC', b'random'):
            self.assertEqual(id3.read_meta(self._write(data)), {})
        self.assertEqual(id3.read_meta(os.path.join(self.dir, 'none.mp3')), {})

    def test_disc_tags(self):
        data = build_id3(3, [_frame_v23('TIT2', '歌'), _frame_v23('TPOS', '1/2')])
        self.assertEqual(id3.read_meta(self._write(data)).get('disc'), '1/2')
        fl = build_flac([('TITLE', '歌'), ('DISCNUMBER', '2')])
        self.assertEqual(id3.read_meta(self._write(fl, 'd.flac')).get('disc'), '2')

    def test_track_no(self):
        self.assertEqual(id3.track_no('3/12'), '3')
        self.assertEqual(id3.track_no('07'), '07')
        self.assertEqual(id3.track_no(''), '')
        self.assertEqual(id3.track_no('A1'), '')


if __name__ == '__main__':
    unittest.main()
