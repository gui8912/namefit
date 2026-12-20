# -*- coding: utf-8 -*-
"""从文件名补全/清理音乐标签回归：解析规则 + 四格式新增字段写入 + 回滚。"""
import os
import shutil
import struct
import sys
import tempfile
import unittest

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from core import id3, tagfill, tagfix  # noqa: E402
from test_tagfix import (build_m4a, build_mp3, build_flac, build_wma,  # noqa: E402
                         _id3_frame, _syncsafe)


class TagFillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_journals = tagfix.TAG_JOURNALS

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='namefit_fill_')
        tagfix.TAG_JOURNALS = os.path.join(self.dir, 'tag_journals')

    def tearDown(self):
        tagfix.TAG_JOURNALS = self.old_journals
        shutil.rmtree(self.dir, ignore_errors=True)

    def put(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def raw(self, p):
        with open(p, 'rb') as f:
            return f.read()

    # ---------- 推断规则 ----------

    def test_parse_name_patterns(self):
        s = tagfill.suggest
        self.assertEqual(s('周杰伦 - 晴天.mp3', {}), {'title': '晴天', 'artist': '周杰伦'})
        self.assertEqual(s('静夜思-李白-886612-320.mp3', {}),
                         {'title': '静夜思', 'artist': '李白'})
        self.assertEqual(s('01. 晴天.mp3', {}), {'title': '晴天'})
        self.assertEqual(s('1-02 夜曲.mp3', {}), {'title': '夜曲'})
        self.assertEqual(s('晴天 [320K].mp3', {}), {'title': '晴天'})
        # 已有任一边时用已有值消歧
        self.assertEqual(s('周杰伦 - 晴天.mp3', {'title': '晴天'}), {'artist': '周杰伦'})
        self.assertEqual(s('静夜思-李白.mp3', {'artist': '李白'}), {'title': '静夜思'})
        # 已有字段不覆盖，只补空缺
        self.assertEqual(s('周杰伦 - 晴天.mp3', {'title': '旧的', 'artist': '别的'}), {})
        # 流水名 / 纯数字不当标题
        for bad in ('track01.mp3', 'audio.mp3', '123.mp3', '未命名.mp3'):
            self.assertEqual(s(bad, {}), {}, bad)
        # 清理标签里的下载尾巴
        self.assertEqual(s('x.mp3', {'title': '晴天-886612-320', 'artist': '周杰伦'}),
                         {'title': '晴天'})

    # ---------- 写入（新增缺失字段） ----------

    def test_fill_mp3_without_id3_adds_tag(self):
        audio = b'\xff\xfb\x90\x00' + b'AUDIO' * 20
        p = self.put('周杰伦 - 晴天.mp3', audio)
        res = tagfix.apply_batch(self.dir, [{'path': p, 'values': {
            'title': '晴天', 'artist': '周杰伦'}}])
        self.assertTrue(res['ok'], res)
        m = id3.read_meta(p)
        self.assertEqual((m.get('title'), m.get('artist')), ('晴天', '周杰伦'))
        data = self.raw(p)
        self.assertTrue(data.endswith(audio), '音频数据原样保留')
        self.assertTrue(data.startswith(b'ID3\x03'))
        self.assertEqual(tagfix.list_journals(1)[0]['kind'], 'fill')
        rb = tagfix.rollback(res['journal_id'])
        self.assertTrue(rb['ok'], rb)
        self.assertEqual(id3.read_meta(p), {})
        self.assertTrue(self.raw(p).endswith(audio))

    def test_fill_mp3_existing_frame_adds_missing(self):
        p = self.put('a.mp3', build_mp3([_id3_frame('TIT2', '晴天')]))
        res = tagfix.apply_batch(self.dir, [{'path': p, 'values': {
            'title': '晴天', 'artist': '周杰伦'}}])
        self.assertTrue(res['ok'], res)
        m = id3.read_meta(p)
        self.assertEqual((m.get('title'), m.get('artist')), ('晴天', '周杰伦'))

    def test_fill_m4a_adds_ilst_item_and_rollback(self):
        p = self.put('a.m4a', build_m4a([(b'\xa9nam', '晴天')]))
        res = tagfix.apply_batch(self.dir, [{'path': p, 'values': {
            'title': '晴天', 'artist': '周杰伦'}}])
        self.assertTrue(res['ok'], res)
        m = id3.read_meta(p)
        self.assertEqual((m.get('title'), m.get('artist')), ('晴天', '周杰伦'))
        data = self.raw(p)
        mdat_pos = data.find(b'mdat')
        stco_pos = data.find(b'stco')
        offset = struct.unpack('>I', data[stco_pos + 12:stco_pos + 16])[0]
        self.assertEqual(offset, mdat_pos + 4, '新增 ilst 项后 stco 仍指向 mdat 载荷起点')
        self.assertTrue(tagfix.rollback(res['journal_id'])['ok'])
        self.assertEqual(id3.read_meta(p).get('artist', ''), '')

    def test_fill_flac_adds_comment(self):
        p = self.put('a.flac', build_flac([('TITLE', '晴天')]))
        res = tagfix.apply_batch(self.dir, [{'path': p, 'values': {
            'title': '晴天', 'artist': '周杰伦', 'album': '叶惠美'}}])
        self.assertTrue(res['ok'], res)
        m = id3.read_meta(p)
        self.assertEqual((m.get('title'), m.get('artist'), m.get('album')),
                         ('晴天', '周杰伦', '叶惠美'))
        self.assertTrue(self.raw(p).endswith(b'fLaCframeaudio'))

    def test_fill_wma_cd_and_new_ecd(self):
        p = self.put('a.wma', build_wma(title='', artist=''))
        res = tagfix.apply_batch(self.dir, [{'path': p, 'values': {
            'title': '晴天', 'artist': '周杰伦', 'album': '叶惠美'}}])
        self.assertTrue(res['ok'], res)
        m = id3.read_meta(p)
        self.assertEqual((m.get('title'), m.get('artist'), m.get('album')),
                         ('晴天', '周杰伦', '叶惠美'))
        self.assertTrue(self.raw(p).endswith(b'ASFDATA' * 8))

    def test_fill_skips_when_already_present(self):
        p = self.put('a.mp3', build_mp3([_id3_frame('TIT2', '晴天'),
                                         _id3_frame('TPE1', '周杰伦')]))
        res = tagfix.apply_batch(self.dir, [{'path': p, 'values': {
            'title': '晴天', 'artist': '周杰伦'}}])
        self.assertFalse(res['ok'])
        self.assertEqual(res['done'], 0)
        self.assertTrue(any('无需补全' in x['reason'] for x in res['skipped']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
