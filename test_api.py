# -*- coding: utf-8 -*-
"""API 业务层回归，不启动端口、不依赖第三方包。"""
import json
import os
import shutil
import sys
import unittest
from unittest import mock  # modified

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import app  # noqa: E402
from core import engine, rules  # noqa: E402

ROOT = os.path.join(BASE, '_test_api')


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        shutil.rmtree(ROOT, ignore_errors=True)
        os.makedirs(ROOT)
        cls.old_presets = app.PRESETS
        cls.old_session = dict(app._SESSION)
        app.PRESETS = os.path.join(ROOT, 'presets.json')

    @classmethod
    def tearDownClass(cls):
        app.PRESETS = cls.old_presets
        app._SESSION.clear()
        app._SESSION.update(cls.old_session)
        shutil.rmtree(ROOT, ignore_errors=True)

    def setUp(self):
        if os.path.exists(app.PRESETS):
            os.remove(app.PRESETS)
        app._SESSION.update({'root': ROOT, 'items': [], 'focus': None, 'sid': ''})

    def test_preset_full_roundtrip(self):
        enabled = {r['id']: False for r in rules.RULES}
        saved = app.Api.presets_save({
            'name': '测试方案', 'enabled': enabled, 'params': {},
            'lower_ext': True, 'auto_dedupe': True,
            'sort_by': 'mtime', 'sort_desc': True, 'target': 'both',
        })
        self.assertTrue(saved['ok'], saved)
        self.assertIsInstance(saved['presets'], list)
        p = saved['presets'][0]
        self.assertEqual(p['name'], '测试方案')
        self.assertTrue(p['lower_ext'])
        self.assertTrue(p['auto_dedupe'])
        self.assertEqual(p['sort_by'], 'mtime')
        self.assertEqual(p['target'], 'both')
        self.assertFalse(any(p['enabled'].values()))
        loaded = app.Api.presets_get()
        self.assertEqual(loaded['presets'][0]['name'], '测试方案')
        deleted = app.Api.presets_delete({'name': '测试方案'})
        self.assertTrue(deleted['ok'])
        self.assertEqual(deleted['presets'], [])

    def test_preview_all_rules_off_means_off(self):
        path = os.path.join(ROOT, '關於第一百一十條.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('x')
        app._SESSION['items'] = [{
            'name': os.path.basename(path), 'dir': ROOT, 'path': path,
            'is_dir': False, 'size': 1, 'mtime': 1,
        }]
        res = app.Api.preview({'enabled': {}, 'params': {}})
        self.assertTrue(res['ok'], res)
        self.assertEqual(res['rows'][0]['new_name'], os.path.basename(path))
        self.assertEqual(res['rows'][0]['status'], 'unchanged')
        single = app.Api.test_name({'name': '第一百一十条', 'enabled': {}, 'params': {}})
        self.assertEqual(single['result'], '第一百一十条')

    def test_stale_session_is_rejected(self):
        app._SESSION['sid'] = 'new-session'
        res = app.Api.preview({'sid': 'old-session', 'enabled': {}, 'params': {}})
        self.assertFalse(res['ok'])
        self.assertTrue(res.get('stale'))
        for sid in ('old-session', '', None):
            clear = app.Api.clear_list({'sid': sid})
            self.assertFalse(clear['ok'], sid)
            self.assertTrue(clear.get('stale'), sid)
        # 显式 new_session 是右键新标签页，允许接管但必须换 sid。
        old_sid = app._SESSION['sid']
        res = app.Api.add_paths({'paths': [], 'new_session': True})
        self.assertTrue(res['ok'])
        self.assertNotEqual(res['sid'], old_sid)
        app._SESSION['sid'] = ''

    def test_dirty_preset_entry_does_not_break_list(self):
        with open(app.PRESETS, 'w', encoding='utf-8') as f:
            json.dump({'坏方案': 'oops'}, f, ensure_ascii=False)
        res = app.Api.presets_get()
        self.assertTrue(res['ok'])
        self.assertEqual(res['presets'], [])

    def test_system_subtree_cannot_be_authorized(self):
        root = os.environ.get('SystemRoot', r'C:\Windows')
        res = app.Api.add_root(os.path.join(root, 'System32'))
        self.assertFalse(res['ok'])
        self.assertIn('子目录', res['error'])

    def test_invalid_preset_name(self):
        self.assertFalse(app.Api.presets_save({'name': ''})['ok'])
        self.assertFalse(app.Api.presets_save({'name': 'x' * 51})['ok'])

    def test_journal_id_rejects_traversal(self):
        self.assertIsNone(engine.get_journal('../config'))
        self.assertIsNone(engine.get_journal('..\\..\\config'))
        self.assertIsNone(engine.get_journal('a/b'))

    def test_add_paths_after_execute_starts_new_batch(self):
        """执行过一批后加文件，旧清单必须自动清空，不能把已改名文件带进下一轮。"""
        old = os.path.join(ROOT, '已改名.txt')
        new = os.path.join(ROOT, '新一批.txt')
        for f in (old, new):
            with open(f, 'w', encoding='utf-8') as fh:
                fh.write('x')
        app._SESSION.update({'items': [{'name': '已改名.txt', 'path': old}],
                             'root': ROOT, 'sid': 'old', 'batch_done': True})
        with mock.patch.object(app.engine, 'check_root_allowed',
                               return_value=(True, '')):
            res = app.Api.add_paths({'paths': [new], 'sid': 'old'})
        self.assertTrue(res['ok'], res)
        names = [i['name'] for i in app._SESSION['items']]
        self.assertEqual(names, ['新一批.txt'], '已改名的旧文件必须被清掉')
        self.assertFalse(app._SESSION['batch_done'])

    def test_scan_keep_batch_only_for_post_write_rescan(self):
        """modified: 执行后的回显重扫保留批次标记，用户主动扫描则清掉。"""
        app._SESSION['batch_done'] = True
        with mock.patch.object(app.engine, 'check_root_allowed',
                               return_value=(True, '')):
            app.Api.scan({'root': ROOT, 'keep_batch': True})
            self.assertTrue(app._SESSION['batch_done'], '回显重扫不能清标记')
            app.Api.scan({'root': ROOT})
            self.assertFalse(app._SESSION['batch_done'], '用户主动扫描要清标记')

    def test_roots_global_toggle_persists(self):
        """modified: 非系统盘全局放行开关要写进配置并回显。"""
        import contextlib

        @contextlib.contextmanager
        def fake_lock():
            yield

        saved = {}
        with mock.patch.object(app.engine, 'config_lock', fake_lock), \
                mock.patch.object(app.engine, 'load_config',
                                  return_value={'trusted_roots': [],
                                                'trust_non_system_drives': False}), \
                mock.patch.object(app.engine, 'save_config',
                                  side_effect=lambda c: saved.update(c)), \
                mock.patch.object(app.engine, '_system_drive', return_value='c:'):
            res = app.Api.roots_global({'trust_non_system_drives': True})
        self.assertTrue(res['ok'], res)
        self.assertTrue(res['trust_non_system_drives'])
        self.assertEqual(res['system_drive'], 'c:')
        self.assertTrue(saved.get('trust_non_system_drives'),
                        '开关必须落盘，否则重启又变回逐目录授权')

    def test_paste_single_dir_switches_root(self):
        """modified: 粘贴单个目录 = 打开该目录（扫描），不是追加到旧清单后面。"""
        old = os.path.join(ROOT, 'old.txt')
        with open(old, 'w', encoding='utf-8') as fh:
            fh.write('x')
        app._SESSION['items'] = [{'name': 'old.txt', 'path': old}]
        app._SESSION['root'] = ROOT
        sub = os.path.join(ROOT, 'paste_dir')
        os.makedirs(sub, exist_ok=True)
        with open(os.path.join(sub, 'a.mp4'), 'w', encoding='utf-8') as fh:
            fh.write('x')
        with mock.patch.object(app.engine, 'check_root_allowed',
                               return_value=(True, '')):
            res = app.Api.add_paths({'paths': [sub], 'as_root': True,
                                     'sid': app._SESSION.get('sid', '')})
        self.assertTrue(res['ok'], res)
        self.assertEqual(res.get('mode'), 'scan', '单目录粘贴必须走扫描语义')
        self.assertEqual(os.path.normcase(res['root']), os.path.normcase(sub))
        names = [i['name'] for i in app._SESSION['items']]
        self.assertEqual(names, ['a.mp4'], '旧清单应被替换，而不是追加')

    def test_paste_single_file_still_appends(self):
        """modified: 单文件粘贴不受 as_root 影响，仍按追加处理。"""
        f = os.path.join(ROOT, 'one.txt')
        with open(f, 'w', encoding='utf-8') as fh:
            fh.write('x')
        with mock.patch.object(app.engine, 'check_root_allowed',
                               return_value=(True, '')):
            res = app.Api.add_paths({'paths': [f], 'as_root': True})
        self.assertTrue(res['ok'], res)
        self.assertNotIn('mode', res)
        self.assertEqual(res['added'], 1)

    def test_pick_files_adds_selected_files(self):
        """modified: 首屏「选择文件」——多选结果要进清单，父目录自动授权。"""
        f1 = os.path.join(ROOT, '选中的A.mp4')
        f2 = os.path.join(ROOT, '选中的B.pdf')
        for f in (f1, f2):
            with open(f, 'w', encoding='utf-8') as fh:
                fh.write('x')
        fake = mock.Mock()
        fake.stdout = '%s\n%s\n' % (f1, f2)
        with mock.patch.object(app.subprocess, 'run', return_value=fake), \
                mock.patch.object(app.Api, 'add_root',
                                  return_value={'ok': True, 'trusted_roots': []}), \
                mock.patch.object(app.engine, 'check_root_allowed',
                                  return_value=(True, '')):
            res = app.Api.pick_files({})
        self.assertTrue(res['ok'], res)
        self.assertEqual(res['count'], 2)
        names = sorted(i['name'] for i in app._SESSION['items'])
        self.assertEqual(names, ['选中的A.mp4', '选中的B.pdf'])
        self.assertTrue(app._SESSION['root'], '清单必须有根目录，预览才能跑')

    def test_pick_files_cancel_is_not_error(self):
        """modified: 用户点取消是正常操作，不能当失败弹红字。"""
        fake = mock.Mock()
        fake.stdout = ''
        with mock.patch.object(app.subprocess, 'run', return_value=fake):
            res = app.Api.pick_files({})
        self.assertTrue(res['ok'])
        self.assertTrue(res['cancel'])
        self.assertEqual(res['count'], 0)

    def test_pick_folder_auth_only_keeps_current_list(self):
        """modified: 授权弹窗里的「浏览…」只授权，不能顺手换掉正在处理的清单。

        路由曾写成 `lambda p: Api.pick_folder()`，把 payload 丢掉，auth_only
        永远不生效；这个用例在那种写法下必然失败。
        """
        keep = os.path.join(ROOT, 'keep.txt')
        with open(keep, 'w', encoding='utf-8') as fh:
            fh.write('x')
        app._SESSION['items'] = [{'name': 'keep.txt', 'path': keep}]
        fake = mock.Mock()
        fake.stdout = ROOT + '\n'
        with mock.patch.object(app.subprocess, 'run', return_value=fake), \
                mock.patch.object(app.Api, 'add_root',
                                  return_value={'ok': True, 'trusted_roots': []}):
            res = app.Api.pick_folder({'auth_only': True})
        self.assertTrue(res['ok'], res)
        self.assertTrue(res.get('auth_only'))
        self.assertEqual(len(app._SESSION['items']), 1,
                         '授权浏览不能清掉正在处理的清单')

    def test_photo_sidecars_matching(self):
        d = os.path.join(ROOT, 'sidecar_cases')
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        names = ['IMG_0001.HEIC', 'IMG_0001.MOV', 'IMG_0002.JPG', 'IMG_0002.JPG.xmp',
                 'IMG_0003.jpg', 'IMG_0003.AAE', 'IMG_0004.png', 'IMG_0004.xmp',
                 'IMG_0004.jpg', 'IMG_0004.mov', 'OTHER.mov', 'notes.txt']
        for n in names:
            with open(os.path.join(d, n), 'wb') as f:
                f.write(b'x')
        items = [{'name': n, 'dir': d, 'path': os.path.join(d, n)}
                 for n in ('IMG_0001.HEIC', 'IMG_0002.JPG', 'IMG_0003.jpg',
                           'IMG_0004.png', 'IMG_0004.jpg')]
        m = app.Api._find_sidecars(items)
        got = {os.path.basename(k): sorted(x['name'] for x in v) for k, v in m.items()}
        self.assertEqual(got.get('IMG_0001.HEIC'), ['IMG_0001.MOV'])
        self.assertEqual(got.get('IMG_0002.JPG'), ['IMG_0002.JPG.xmp'])
        self.assertEqual(got.get('IMG_0003.jpg'), ['IMG_0003.AAE'])
        # 同名不同扩展：随行文件只挂到第一张，不重复改
        self.assertEqual(got.get('IMG_0004.png'), ['IMG_0004.mov', 'IMG_0004.xmp'])
        self.assertNotIn('IMG_0004.jpg', got)
        self.assertNotIn(os.path.join(d, 'OTHER.mov'),
                         [x['path'] for v in m.values() for x in v],
                         '无同名照片的 mov 不能被带上')
        shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
