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
