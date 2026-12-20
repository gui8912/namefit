# -*- coding: utf-8 -*-
"""音乐标签修正（繁→简）回归：MP3 / FLAC / M4A / WMA 的读、写、校验与回滚。

测试文件全部现场构造最小容器，不依赖真实音频；日志目录指向临时目录，不碰真实 data。
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from core import id3, tagfix, text_norm  # noqa: E402


# ---------- 构造夹具 ----------

def _syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def _id3_frame(fid, text, ver=3, enc=1):
    if enc == 3:
        body = b'\x03' + text.encode('utf-8')
    elif enc == 0:
        body = b'\x00' + text.encode('gbk')
    else:
        body = b'\x01\xff\xfe' + text.encode('utf-16-le')
    size = _syncsafe(len(body)) if ver == 4 else struct.pack('>I', len(body))
    return fid.encode('ascii') + size + b'\x00\x00' + body


def build_mp3(frames, ver=3, audio=b'\xff\xfb\x90\x00' + b'AUDIO' * 20):
    body = b''.join(frames)
    return b'ID3' + bytes([ver, 0, 0]) + _syncsafe(len(body)) + body + audio


def build_flac(entries, audio=b'fLaCframeaudio'):
    vendor = b'namefit-test'
    data = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(entries))
    for k, v in entries:
        item = k.encode('ascii') + b'=' + v.encode('utf-8')
        data += struct.pack('<I', len(item)) + item
    return b'fLaC' + bytes([0x84]) + len(data).to_bytes(3, 'big') + data + audio


def _mp4_box(typ, payload):
    return struct.pack('>I', len(payload) + 8) + typ + payload


def _mp4_item(box, text, dtype=1):
    if dtype == 1:
        raw = text.encode('utf-8')
    else:
        raw = text.encode('utf-16-be')
    data = struct.pack('>I', dtype) + b'\x00\x00\x00\x00' + raw
    return _mp4_box(box, _mp4_box(b'data', data))


def _mp4_stco(offset, count=1):
    payload = b'\x00\x00\x00\x00' + struct.pack('>I', count)
    for i in range(count):
        payload += struct.pack('>I', offset + i * 16)
    return _mp4_box(b'stco', payload)


def _mp4_disk_item(num, total):
    data = struct.pack('>I', 0) + b'\x00\x00\x00\x00' + struct.pack('>HH', num, total)
    return _mp4_box(b'disk', _mp4_box(b'data', data))


def build_m4a(items, moov_first=True, with_stco=True, tail=b''):
    ftyp = _mp4_box(b'ftyp', b'M4A \x00\x00\x00\x00M4A mp42isom')
    parts = []
    for it in items:
        if len(it) == 3 and it[2] == 'disk':
            parts.append(_mp4_disk_item(it[0], it[1]))
        else:
            k, v = it
            parts.append(_mp4_item(k, v))
    ilst = _mp4_box(b'ilst', b''.join(parts))
    meta = _mp4_box(b'meta', b'\x00\x00\x00\x00' + ilst)
    udta = _mp4_box(b'udta', meta)
    mdat_payload = b'FAKEAUDIO' * 12
    mdat = _mp4_box(b'mdat', mdat_payload)
    if with_stco:
        # 偏移先占位，算完总长再回填
        def make_moov(stco_off):
            stco = _mp4_stco(stco_off)
            stbl = _mp4_box(b'stbl', stco)
            minf = _mp4_box(b'minf', stbl)
            mdia = _mp4_box(b'mdia', minf)
            trak = _mp4_box(b'trak', mdia)
            return _mp4_box(b'moov', trak + udta)
        guess = make_moov(0)
        moov_len = len(guess)
        mdat_start = (len(ftyp) + moov_len + 8) if moov_first else (len(ftyp) + 8)
        moov = make_moov(mdat_start)
        assert len(moov) == moov_len
    else:
        moov = _mp4_box(b'moov', udta)
    body = (ftyp + moov + mdat) if moov_first else (ftyp + mdat + moov)
    return body + tail


_ASF_HEADER = b'\x30\x26\xb2\x75\x8e\x66\xcf\x11\xa6\xd9\x00\xaa\x00\x62\xce\x6c'
_ASF_CD = b'\x33\x26\xb2\x75\x8e\x66\xcf\x11\xa6\xd9\x00\xaa\x00\x62\xce\x6c'
_ASF_ECD = b'\x40\xa4\xd0\xd2\x07\xe3\xd2\x11\x97\xf0\x00\xa0\xc9\x5e\xa8\x50'


def _asf_u16(s):
    return s.encode('utf-16-le')


def build_wma(title='', artist='', ecd=None, data=b'ASFDATA' * 8):
    cd_strings = [_asf_u16(title), _asf_u16(artist), _asf_u16(''), _asf_u16(''), _asf_u16('')]
    cd_content = struct.pack('<5H', *[len(x) for x in cd_strings]) + b''.join(cd_strings)
    cd_obj = _ASF_CD + struct.pack('<Q', 24 + len(cd_content)) + cd_content
    objs = [cd_obj]
    if ecd:
        items = []
        for name, val in ecd:
            n = _asf_u16(name)
            v = _asf_u16(val)
            items.append(struct.pack('<H', len(n)) + n + struct.pack('<HH', 0, len(v)) + v)
        ecd_content = struct.pack('<H', len(items)) + b''.join(items)
        objs.append(_ASF_ECD + struct.pack('<Q', 24 + len(ecd_content)) + ecd_content)
    payload = struct.pack('<I', len(objs)) + b'\x01\x02' + b''.join(objs)
    header = _ASF_HEADER + struct.pack('<Q', 24 + len(payload)) + payload
    return header + data


class TagFixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_journals = tagfix.TAG_JOURNALS

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='namefit_tag_')
        tagfix.TAG_JOURNALS = os.path.join(self.dir, 'tag_journals')

    def tearDown(self):
        tagfix.TAG_JOURNALS = self.old_journals
        shutil.rmtree(self.dir, ignore_errors=True)

    def put(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def read(self, p):
        with open(p, 'rb') as f:
            return f.read()

    # ---------- 读 ----------

    def test_read_m4a_and_wma(self):
        p = self.put('a.m4a', build_m4a([
            (b'\xa9nam', '舊歌名'), (b'\xa9ART', '歌手'), (b'\xa9alb', '專輯'),
            (b'aART', '合輯歌手'), (b'\xa9gen', '流行')]))
        m = id3.read_meta(p)
        self.assertEqual(m['title'], '舊歌名')
        self.assertEqual(m['artist'], '歌手')
        self.assertEqual(m['album'], '專輯')
        self.assertEqual(m['album_artist'], '合輯歌手')
        self.assertEqual(m['genre'], '流行')

        p2 = self.put('b.wma', build_wma(
            title='舊標題', artist='歌手甲',
            ecd=[('WM/AlbumTitle', '專輯名'), ('WM/AlbumArtist', '群星'), ('WM/Genre', '經典')]))
        m2 = id3.read_meta(p2)
        self.assertEqual(m2['title'], '舊標題')
        self.assertEqual(m2['artist'], '歌手甲')
        self.assertEqual(m2['album'], '專輯名')
        self.assertEqual(m2['album_artist'], '群星')
        self.assertEqual(m2['genre'], '經典')

    def test_read_disc_m4a_wma(self):
        p = self.put('d.m4a', build_m4a([(b'\xa9nam', '歌'), (2, 3, 'disk')]))
        self.assertEqual(id3.read_meta(p).get('disc'), '2/3')
        p2 = self.put('d.wma', build_wma(title='歌', ecd=[('WM/PartOfSet', '1/2')]))
        self.assertEqual(id3.read_meta(p2).get('disc'), '1/2')

    def test_gbk_in_id3_encoding_zero(self):
        # 老中文 MP3 把 GBK 写进 0 号编码：要能解出汉字，转简才有意义
        data = build_mp3([_id3_frame('TIT2', '檔案', enc=0)])
        self.assertEqual(id3.read_meta(self.put('gbk.mp3', data)).get('title'), '檔案')

    # ---------- 写：四种格式 ----------

    def test_mp3_v23_and_v24_roundtrip(self):
        for ver in (3, 4):
            audio = b'\xff\xfb\x90\x00' + b'AUDIO' * 16
            data = build_mp3([
                _id3_frame('TIT2', '舊歌名（現場）', ver=ver),
                _id3_frame('TPE1', '張三', ver=ver),
                _id3_frame('TALB', '專輯', ver=ver),
                _id3_frame('TRCK', '3/12', ver=ver),
            ], ver=ver, audio=audio)
            p = self.put('v%d.mp3' % ver, data)
            ch = tagfix.plan_changes(p)
            self.assertEqual(set(ch), {'title', 'artist', 'album'})
            self.assertEqual(ch['title'][1], '旧歌名（现场）')
            res = tagfix.apply_batch(self.dir, [{'path': p}])
            self.assertTrue(res['ok'], res)
            self.assertEqual(res['done'], 1)
            self.assertEqual(self.read(p)[-len(audio):], audio, '音频数据必须原样保留')
            m = id3.read_meta(p)
            self.assertEqual(m['title'], '旧歌名（现场）')
            self.assertEqual(m['artist'], '张三')
            self.assertEqual(m['album'], '专辑')
            self.assertEqual(m['track'], '3/12', '不动的帧要保留')

    def test_flac_roundtrip_keeps_other_comments(self):
        audio = b'fLaCframedata' * 4
        data = build_flac([('TITLE', '夜曲'), ('ARTIST', '周杰倫'),
                           ('ALBUM', '十一月的蕭邦'), ('TRACKNUMBER', '1')], audio=audio)
        p = self.put('a.flac', data)
        res = tagfix.apply_batch(self.dir, [{'path': p}])
        self.assertTrue(res['ok'], res)
        self.assertEqual(self.read(p)[-len(audio):], audio)
        m = id3.read_meta(p)
        self.assertEqual(m['title'], '夜曲')
        self.assertEqual(m['artist'], '周杰伦')
        self.assertEqual(m['album'], '十一月的萧邦')
        self.assertEqual(m['track'], '1')

    def test_m4a_roundtrip_moov_first_shifts_stco(self):
        p = self.put('a.m4a', build_m4a([
            (b'\xa9nam', '短'), (b'\xa9ART', '張學友'), (b'\xa9alb', '專輯'),
            (b'trkn', '1')]))
        # 换成更长的标题，逼 moov 体积变化 → stco 偏移必须跟着挪
        before = self.read(p)
        res = tagfix.apply_batch(self.dir, [{'path': p}])
        self.assertTrue(res['ok'], res)
        m = id3.read_meta(p)
        self.assertEqual(m['artist'], '张学友')
        self.assertEqual(m['album'], '专辑')
        after = self.read(p)
        # mdat 内容仍在且 stco 指向正确位置（mdat 载荷起始处能读到 FAKEAUDIO）
        idx = after.find(b'mdat')
        self.assertGreater(idx, 0)
        # 手工再写一次更长值，验证偏移修正确实生效
        tagfix.apply_values(p, {'title': '这是一个明显更长的标题名称'})
        after2 = self.read(p)
        mdat_pos = after2.find(b'mdat')
        self.assertEqual(id3.read_meta(p)['title'], '这是一个明显更长的标题名称')
        stco_pos = after2.find(b'stco')
        count = struct.unpack('>I', after2[stco_pos + 8:stco_pos + 12])[0]
        offset = struct.unpack('>I', after2[stco_pos + 12:stco_pos + 16])[0]
        self.assertEqual(count, 1)
        self.assertEqual(offset, mdat_pos + 4, 'stco 指向 mdat 载荷起点')
        self.assertEqual(after2[offset:offset + 9], b'FAKEAUDIO')
        self.assertNotEqual(before, after2)
        # 回读标题仍是简体
        self.assertEqual(id3.read_meta(p)['title'], '这是一个明显更长的标题名称')

    def test_m4a_moov_after_mdat(self):
        p = self.put('b.m4a', build_m4a([(b'\xa9nam', '舊歌')], moov_first=False, with_stco=False))
        res = tagfix.apply_batch(self.dir, [{'path': p}])
        self.assertTrue(res['ok'], res)
        self.assertEqual(id3.read_meta(p)['title'], '旧歌')
        self.assertTrue(self.read(p).startswith(b'\x00\x00\x00'))
        self.assertIn(b'mdat', self.read(p)[:60], 'mdat 仍在前')

    def test_m4a_trailing_garbage_preserved(self):
        # 少数 M4A 在完整 mdat 后附了非标准尾部数据（真实样本约 86KB）：
        # 顶层解析应容忍并在改写后原样保留，stco 偏移仍指向 mdat 载荷起点
        import time
        tail = b'\xae%6p@\n' + b'\xc1\xb1' * 8000
        p = self.put('t.m4a', build_m4a([
            (b'\xa9nam', '舊歌'), (b'\xa9ART', '張學友')], tail=tail))
        res = tagfix.apply_batch(self.dir, [{'path': p}])
        self.assertTrue(res['ok'], res)
        self.assertEqual(id3.read_meta(p)['title'], '旧歌')
        self.assertEqual(id3.read_meta(p)['artist'], '张学友')
        self.assertTrue(self.read(p).endswith(tail), '尾部数据要原样保留')
        # 回滚后尾部仍在、标签恢复原文
        self.assertTrue(tagfix.rollback(res['journal_id'])['ok'])
        self.assertEqual(id3.read_meta(p)['title'], '舊歌')
        self.assertTrue(self.read(p).endswith(tail))
        # 再改一个明显更长的标题 → moov 变长，stco 必须平移且尾巴仍完整保留
        tagfix.apply_values(p, {'title': '这是一个明显更长的标题名称用来撑大moov长度'})
        data = self.read(p)
        self.assertTrue(data.endswith(tail), '尾部数据要原样保留')
        mdat_pos = data.find(b'mdat')
        stco_pos = data.find(b'stco')
        offset = struct.unpack('>I', data[stco_pos + 12:stco_pos + 16])[0]
        self.assertEqual(offset, mdat_pos + 4, 'moov 变长后 stco 仍应指向 mdat 载荷起点')
        self.assertEqual(data[offset:offset + 9], b'FAKEAUDIO')

    def test_async_progress_and_rollback(self):
        import time
        p1 = self.put('a.mp3', build_mp3([_id3_frame('TIT2', '舊歌')]))
        p2 = self.put('b.flac', build_flac([('TITLE', '舊曲'), ('ARTIST', '王菲')]))
        r = tagfix.start_batch(self.dir, [{'path': p1}, {'path': p2}])
        self.assertTrue(r['ok'] and r['started'])
        jid = r['journal_id']
        last = None
        for _ in range(200):
            last = tagfix.get_progress(jid)
            if last.get('status') != 'running':
                break
            time.sleep(0.02)
        self.assertEqual(last['status'], 'done', last)
        self.assertEqual(last['result']['done'], 2)
        self.assertEqual((last['processed'], last['total']), (2, 2))
        self.assertEqual(id3.read_meta(p1)['title'], '旧歌')
        rb = tagfix.start_rollback(jid)
        self.assertTrue(rb['ok'] and rb['started'])
        for _ in range(200):
            last = tagfix.get_progress(jid)
            if last.get('status') != 'running':
                break
            time.sleep(0.02)
        self.assertEqual(last['status'], 'done', last)
        self.assertEqual(last['result']['restored'], 2)
        self.assertEqual(id3.read_meta(p1)['title'], '舊歌')
        # 服务重启后内存进度丢失：从日志文件也能还原终态
        tagfix._PROGRESS.clear()
        tagfix._PROGRESS_ORDER.clear()
        disk = tagfix.get_progress(jid)
        self.assertEqual(disk['status'], 'done')
        self.assertTrue(disk['result']['ok'])

    def test_wma_roundtrip(self):
        p = self.put('a.wma', build_wma(
            title='舊標題', artist='張學友',
            ecd=[('WM/AlbumTitle', '吻別'), ('WM/AlbumArtist', '寶麗金'),
                 ('WM/TrackNumber', '3')]))
        res = tagfix.apply_batch(self.dir, [{'path': p}])
        self.assertTrue(res['ok'], res)
        m = id3.read_meta(p)
        self.assertEqual(m['title'], '旧标题')
        self.assertEqual(m['artist'], '张学友')
        self.assertEqual(m['album'], '吻别')
        self.assertEqual(m['album_artist'], '宝丽金')
        self.assertEqual(m['track'], '3')
        self.assertTrue(self.read(p).endswith(b'ASFDATA' * 8))

    # ---------- 回滚 / 校验 / 跳过 ----------

    def test_rollback_restores_original_values(self):
        p1 = self.put('a.mp3', build_mp3([_id3_frame('TIT2', '舊歌'), _id3_frame('TPE1', '張三')]))
        p2 = self.put('b.wma', build_wma(title='舊標題', artist='李四'))
        res = tagfix.apply_batch(self.dir, [{'path': p1}, {'path': p2}])
        self.assertEqual(res['done'], 2, res)
        self.assertEqual(id3.read_meta(p1)['title'], '旧歌')
        rb = tagfix.rollback(res['journal_id'])
        self.assertTrue(rb['ok'], rb)
        self.assertEqual(rb['restored'], 2)
        self.assertEqual(id3.read_meta(p1)['title'], '舊歌')
        self.assertEqual(id3.read_meta(p1)['artist'], '張三')
        self.assertEqual(id3.read_meta(p2)['title'], '舊標題')
        with self.assertRaises(ValueError):
            tagfix.rollback(res['journal_id'])

    def test_skip_unchanged_and_unsupported(self):
        plain = self.put('plain.mp3', b'\xff\xfb\x90\x00' + b'NOID3' * 5)
        ok = self.put('ok.mp3', build_mp3([_id3_frame('TIT2', '已经是简体')]))
        wav = self.put('a.wav', b'RIFF....WAVE')
        res = tagfix.apply_batch(self.dir, [{'path': plain}, {'path': ok}, {'path': wav}])
        self.assertFalse(res['ok'])
        self.assertEqual(res['done'], 0)
        reasons = [s['reason'] for s in res['skipped']]
        self.assertEqual(len(reasons), 3)
        self.assertTrue(any('已无需修正' in r for r in reasons))
        self.assertTrue(any('不支持' in r for r in reasons))

    def test_unsupported_id3_flags_fails_without_touching_file(self):
        # 带页脚标志（0x10）的 ID3 不自动改：应进 failed，文件一字节不变
        body = _id3_frame('TIT2', '舊歌')
        raw = b'ID3\x04\x00\x10' + _syncsafe(len(body)) + body + b'\xff\xfb\x90\x00' + b'X' * 30
        p = self.put('odd.mp3', raw)
        res = tagfix.apply_batch(self.dir, [{'path': p}])
        self.assertFalse(res['ok'])
        self.assertEqual(res['done'], 0)
        self.assertEqual(len(res['failed']), 1)
        self.assertEqual(self.read(p), raw)

    def test_apply_values_noop(self):
        p = self.put('a.mp3', build_mp3([_id3_frame('TIT2', '旧歌')]))
        self.assertFalse(tagfix.apply_values(p, {'title': '旧歌'}))
        self.assertFalse(tagfix.apply_values(p, {'album': '不存在字段'}))

    def test_text_conversion_reuse(self):
        # 与文件名「繁体转简体」同一套转换：确保这里没另起一套简化表
        self.assertEqual(text_norm.to_simplified('電視劇《三生三世十里桃花》'),
                         '电视剧《三生三世十里桃花》')
        ch = tagfix.changes_for_meta({'title': '喜歡你', 'artist': '張學友', 'album': '普通话'})
        self.assertEqual(ch, {'title': ('喜歡你', '喜欢你'), 'artist': ('張學友', '张学友')})


if __name__ == '__main__':
    unittest.main(verbosity=2)
