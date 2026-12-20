# -*- coding: utf-8 -*-
"""改名/回滚安全回归。只操作项目内的 _test_safety 沙箱。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock  # modified

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from core import engine  # noqa: E402

class EngineSafetyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ROOT = tempfile.mkdtemp(prefix='rename_safety_')
        cls.old_config_path = engine.CONFIG
        cls.old_journals = engine.JOURNALS
        # 测试不读写真实 data/config.json，Ctrl-C 中断也不会污染用户白名单。
        engine.CONFIG = os.path.join(cls.ROOT, 'config.json')
        engine.save_config({'trusted_roots': [cls.ROOT], 'max_scan': 5000,
                            'journal_keep': 300, 'lower_ext': False})

    @classmethod
    def tearDownClass(cls):
        engine.CONFIG = cls.old_config_path
        engine.JOURNALS = cls.old_journals
        shutil.rmtree(cls.ROOT, ignore_errors=True)

    def setUp(self):
        # 短随机目录避免测试方法名把完整路径顶到 Windows MAX_PATH。
        self.dir = tempfile.mkdtemp(prefix='t_', dir=self.ROOT)
        engine.JOURNALS = os.path.join(self.dir, 'journals')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, name, text=None):
        p = os.path.join(self.dir, name)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(name if text is None else text)
        return p

    def read(self, name):
        with open(os.path.join(self.dir, name), encoding='utf-8') as f:
            return f.read()

    def run_rename(self, mapping):
        pairs = [{'src': os.path.join(self.dir, old), 'new_name': new}
                 for old, new in mapping]
        res = engine.execute(self.dir, pairs, note='safety-test')
        self.assertTrue(res['ok'], res)
        self.assertEqual(res['done'], len(mapping), res)
        return res

    def test_swap_rename_and_rollback(self):
        self.make('A.txt', 'A')
        self.make('B.txt', 'B')
        res = self.run_rename([('A.txt', 'B.txt'), ('B.txt', 'A.txt')])
        self.assertEqual(self.read('A.txt'), 'B')
        rb = engine.rollback(res['journal_id'])
        self.assertTrue(rb['ok'], rb)
        self.assertEqual(rb['done'], 2)
        self.assertEqual(self.read('A.txt'), 'A')
        self.assertEqual(self.read('B.txt'), 'B')

    def test_three_cycle_rename_and_rollback(self):
        for n in ('A.txt', 'B.txt', 'C.txt'):
            self.make(n)
        res = self.run_rename([('A.txt', 'B.txt'), ('B.txt', 'C.txt'), ('C.txt', 'A.txt')])
        rb = engine.rollback(res['journal_id'])
        self.assertTrue(rb['ok'], rb)
        self.assertEqual(rb['done'], 3)
        for n in ('A.txt', 'B.txt', 'C.txt'):
            self.assertEqual(self.read(n), n)

    def test_rollback_does_not_overwrite_new_file_and_can_retry(self):
        src = self.make('A.txt', 'old')
        res = self.run_rename([('A.txt', 'B.txt')])
        self.make('A.txt', 'new-file-must-survive')
        rb = engine.rollback(res['journal_id'])
        self.assertFalse(rb['ok'])
        self.assertEqual(len(rb['skipped']), 1)
        self.assertEqual(self.read('A.txt'), 'new-file-must-survive')
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'B.txt')))
        # 用户移走占用文件后，可再次回滚同一日志。
        os.replace(src, os.path.join(self.dir, 'keep.txt'))
        rb2 = engine.rollback(res['journal_id'])
        self.assertTrue(rb2['ok'], rb2)
        self.assertEqual(self.read('A.txt'), 'old')
        self.assertEqual(self.read('keep.txt'),
                         'new-file-must-survive')

    def test_partial_rollback_tracks_each_move(self):
        self.make('A.txt', 'A')
        self.make('B.txt', 'B')
        res = self.run_rename([('A.txt', 'X.txt'), ('B.txt', 'Y.txt')])
        # 暂时移走，保留原文件身份；模拟“文件稍后回到原位”，而不是新建一个同名文件。
        held = os.path.join(self.dir, 'held')
        os.replace(os.path.join(self.dir, 'Y.txt'), held)
        rb = engine.rollback(res['journal_id'])
        self.assertFalse(rb['ok'])
        self.assertEqual(rb['done'], 1)
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'A.txt')))
        self.assertFalse(engine.get_journal(res['journal_id'])['rolled_back'])
        # 原文件回到改名后的位置后，第二次只处理剩余项。
        os.replace(held, os.path.join(self.dir, 'Y.txt'))
        rb2 = engine.rollback(res['journal_id'])
        self.assertTrue(rb2['ok'], rb2)
        self.assertEqual(rb2['done'], 1)
        self.assertTrue(engine.get_journal(res['journal_id'])['rolled_back'])
        self.assertEqual(self.read('B.txt'), 'B')

    def test_crash_after_staging_can_recover(self):
        self.make('A.txt', 'A')
        self.make('B.txt', 'B')
        real_rename = engine.os.rename
        calls = {'n': 0}

        def crash_after_first(src, dst):
            real_rename(src, dst)
            calls['n'] += 1
            if calls['n'] == 1:
                raise RuntimeError('simulated power failure')

        engine.os.rename = crash_after_first
        jid = None
        try:
            engine.execute(self.dir, [
                {'src': os.path.join(self.dir, 'A.txt'), 'new_name': 'X.txt'},
                {'src': os.path.join(self.dir, 'B.txt'), 'new_name': 'Y.txt'},
            ])
        except RuntimeError:
            files = [f for f in os.listdir(engine.JOURNALS) if f.endswith('.json')]
            self.assertEqual(len(files), 1)
            jid = files[0][:-5]
        finally:
            engine.os.rename = real_rename
        self.assertIsNotNone(jid)
        self.assertTrue(engine.get_journal(jid)['staged'])
        rb = engine.rollback(jid)
        self.assertTrue(rb['ok'], rb)
        self.assertEqual(self.read('A.txt'), 'A')
        self.assertEqual(self.read('B.txt'), 'B')
        self.assertFalse([n for n in os.listdir(self.dir) if n.startswith('.~')])

    def test_long_name_uses_short_temp_name(self):
        # 当前 Windows 未启用长路径策略，沙箱全路径需控制在 260 字以内；
        # 另用 _temp_path 的长度断言覆盖“临时名不能拼原名”的回归。
        name = '长' * 150 + '.txt'
        self.make(name, 'content')
        res = self.run_rename([(name, '短.txt')])
        self.assertTrue(os.path.exists(os.path.join(self.dir, '短.txt')))
        self.assertLess(len(os.path.basename(engine._temp_path(name, 'ren'))), 40)
        rb = engine.rollback(res['journal_id'])
        self.assertTrue(rb['ok'], rb)
        self.assertTrue(os.path.exists(os.path.join(self.dir, name)))

    def test_auto_dedupe_protects_other_planned_target(self):
        rows = [
            {'dir': self.dir, 'old_name': 'a.txt', 'new_name': 'X(1).txt', 'status': 'ok'},
            {'dir': self.dir, 'old_name': 'b.txt', 'new_name': 'X.txt', 'status': 'conflict'},
        ]
        engine.auto_resolve_conflicts(rows)
        self.assertEqual(rows[1]['new_name'], 'X(2).txt')
        self.assertEqual(rows[1]['status'], 'ok')

    def test_natural_sort_orders_numbers(self):
        items = [{'name': n, 'dir': self.dir, 'path': os.path.join(self.dir, n),
                  'is_dir': False, 'size': 0, 'mtime': 0}
                 for n in ['10.txt', '2.txt', '1.txt', 'a10', 'a2', 'a1']]
        got = [x['name'] for x in engine.sort_items(items, 'name_nat')]
        self.assertEqual(got, ['1.txt', '2.txt', '10.txt', 'a1', 'a2', 'a10'])
        # 老行为保持不变：字典序仍是 1、10、2
        self.assertEqual([x['name'] for x in engine.sort_items(items, 'name')][:3],
                         ['1.txt', '10.txt', '2.txt'])

    def test_seq_share_group_numbers_pairs_together(self):
        for n in ['报告.docx', '报告.pdf', '附件.docx', '附件.pdf']:
            self.make(n, 'x')
        items, _ = engine.scan(self.dir)
        rows = engine.build_preview(
            items, {'seq': True},
            {'seq': {'start': 1, 'digits': 2, 'sep': '_',
                     'pos': 'prefix', 'share_group': True}})
        got = {r['old_name']: r['new_name'] for r in rows}
        self.assertEqual(got['报告.docx'], '01_报告.docx')
        self.assertEqual(got['报告.pdf'], '01_报告.pdf')
        self.assertEqual(got['附件.docx'], '02_附件.docx')
        self.assertEqual(got['附件.pdf'], '02_附件.pdf')

    def test_parent_and_child_cannot_be_renamed_together(self):
        parent = os.path.join(self.dir, 'ＡＢＣ')
        os.makedirs(parent)
        child = os.path.join(parent, 'a.txt')
        with open(child, 'w', encoding='utf-8') as f:
            f.write('A')
        items = [
            {'name': 'ＡＢＣ', 'dir': self.dir, 'path': parent,
             'is_dir': True, 'size': 0, 'mtime': 0},
            {'name': 'a.txt', 'dir': parent, 'path': child,
             'is_dir': False, 'size': 1, 'mtime': 0},
        ]
        rows = engine.build_preview(items)
        by_name = {r['old_name']: r for r in rows}
        # modified: 子项 a.txt 无变化，父目录可单独改名，不再被无变化的内部条目挡住；
        # 真正同批提交「父 + 子」时执行层仍整批拒绝（下面这条断言不变）。
        self.assertEqual(by_name['ＡＢＣ']['status'], 'ok')
        with self.assertRaises(ValueError):
            engine.execute(self.dir, [
                {'src': child, 'new_name': 'b.txt'},
                {'src': parent, 'new_name': 'XYZ'},
            ])
        self.assertTrue(os.path.exists(child))
        self.assertFalse([n for n in os.listdir(self.dir) if n.startswith('.~')])

    def test_rollback_crash_is_recoverable(self):
        self.make('A.txt', 'A')
        self.make('B.txt', 'B')
        res = self.run_rename([('A.txt', 'X.txt'), ('B.txt', 'Y.txt')])
        real_rename = engine.os.rename
        calls = {'n': 0}

        def crash_after_first(src, dst):
            real_rename(src, dst)
            calls['n'] += 1
            if calls['n'] == 1:
                raise RuntimeError('simulated rollback crash')

        engine.os.rename = crash_after_first
        try:
            engine.rollback(res['journal_id'])
        except RuntimeError:
            pass
        finally:
            engine.os.rename = real_rename
        j = engine.get_journal(res['journal_id'])
        self.assertTrue(j.get('rb_staged'))
        rb = engine.rollback(res['journal_id'])
        self.assertTrue(rb['ok'], rb)
        self.assertEqual(self.read('A.txt'), 'A')
        self.assertEqual(self.read('B.txt'), 'B')
        self.assertFalse([n for n in os.listdir(self.dir) if n.startswith('.~')])

    def test_phase2_failure_leaves_no_unreported_orphan(self):
        self.make('A.txt', 'A')
        real_rename = engine.os.rename
        calls = {'n': 0}

        def fail_move_and_restore(src, dst):
            calls['n'] += 1
            if calls['n'] >= 2:
                raise OSError('simulated move failure')
            return real_rename(src, dst)

        engine.os.rename = fail_move_and_restore
        try:
            res = engine.execute(self.dir, [
                {'src': os.path.join(self.dir, 'A.txt'), 'new_name': 'B.txt'},
            ])
        finally:
            engine.os.rename = real_rename
        self.assertFalse(res['ok'])
        self.assertTrue([n for n in os.listdir(self.dir) if n.startswith('.~ren~')])
        j = engine.get_journal(res['journal_id'])
        self.assertEqual(j['status'], 'partial_orphan')
        self.assertTrue(j['staged'])
        rb = engine.rollback(res['journal_id'])
        self.assertTrue(rb['ok'], rb)
        self.assertEqual(self.read('A.txt'), 'A')
        self.assertFalse([n for n in os.listdir(self.dir) if n.startswith('.~')])

    def test_rollback_refuses_replaced_file(self):
        self.make('A.txt', 'A')
        res = self.run_rename([('A.txt', 'X.txt')])
        os.remove(os.path.join(self.dir, 'X.txt'))
        self.make('X.txt', 'USER-NEW')
        rb = engine.rollback(res['journal_id'])
        self.assertFalse(rb['ok'])
        self.assertEqual(len(rb['skipped']), 1)
        self.assertEqual(self.read('X.txt'), 'USER-NEW')
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'A.txt')))

    def test_unc_path_is_blocked(self):
        self.assertTrue(engine.is_path_blocked(r'\\localhost\C$\Windows'))
        ok, reason = engine.check_root_allowed(r'\\localhost\C$\Windows')
        self.assertFalse(ok)
        self.assertIn('网络共享', reason)

    @unittest.skipUnless(os.name == 'nt', 'junction 仅 Windows')
    def test_junction_alias_cannot_bypass_parent_check(self):
        real = os.path.join(self.dir, 'real')
        sub = os.path.join(real, 'sub')
        os.makedirs(sub)
        child = os.path.join(sub, 't.txt')
        with open(child, 'w', encoding='utf-8') as f:
            f.write('T')
        alias = os.path.join(self.dir, 'link')
        p = subprocess.run(['cmd', '/c', 'mklink', '/J', alias, real],
                           capture_output=True, text=True,
                           encoding='mbcs', errors='ignore')
        if p.returncode != 0:
            self.skipTest('当前卷不支持 junction：' + p.stderr)
        with self.assertRaises(ValueError):
            engine.execute(self.dir, [
                {'src': alias, 'new_name': 'link2'},
                {'src': child, 'new_name': 't2.txt'},
            ])
        self.assertTrue(os.path.exists(child))
        os.rmdir(alias)

    def test_reading_journals_during_execute_is_safe(self):
        mapping = []
        for i in range(30):
            name = 'f%02d.txt' % i
            self.make(name, name)
            mapping.append((name, 'n%02d.txt' % i))
        errors = []
        done = {'v': False}

        def reader():
            while not done['v']:
                try:
                    engine.list_journals()
                    engine.list_journals()
                except Exception as e:
                    errors.append(repr(e))

        t = threading.Thread(target=reader)
        t.start()
        try:
            res = self.run_rename(mapping)
        finally:
            done['v'] = True
            t.join()
        self.assertFalse(errors, errors[:3])
        self.assertTrue(res['ok'])

    def test_concurrent_rollback_is_serialized(self):
        self.make('A.txt', 'A')
        res = self.run_rename([('A.txt', 'X.txt')])
        results = []
        errors = []

        def work():
            try:
                results.append(engine.rollback(res['journal_id']))
            except Exception as e:
                errors.append(str(e))

        threads = [threading.Thread(target=work) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in results if r.get('ok')), 1, (results, errors))
        self.assertEqual(len(errors), 2)
        self.assertEqual(self.read('A.txt'), 'A')
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'X.txt')))

    def test_scan_include_exclude_filters(self):
        self.make('年报.pdf')
        self.make('年报.docx')
        self.make('~$年报.docx')
        self.make('会议2026年总结.txt')
        sub = os.path.join(self.dir, '子目录')
        os.makedirs(sub)
        with open(os.path.join(sub, '附件.PDF'), 'w') as f:
            f.write('x')
        items, truncated = engine.scan(self.dir, recursive=True,
                                       include='pdf;docx', exclude='~$*')
        names = sorted(i['name'] for i in items)
        self.assertEqual(names, ['年报.docx', '年报.pdf', '附件.PDF'])
        self.assertFalse(truncated)
        items2, _ = engine.scan(self.dir, include='2026')
        self.assertEqual([i['name'] for i in items2], ['会议2026年总结.txt'])
        # 目录不受文件类型筛选影响，勾“包含文件夹”时仍可出现。
        items3, _ = engine.scan(self.dir, include_dirs=True, include='pdf', exclude='年报')
        self.assertIn('子目录', [i['name'] for i in items3])
        self.assertNotIn('年报.pdf', [i['name'] for i in items3])

    def test_scan_skips_nas_junk_dirs(self):  # modified
        """A2：回收站、快照、缩略图库不参与扫描，递归与不递归都要跳过。"""
        self.make('正常.txt', 'x')
        for d in ('#recycle', '@eaDir', '@Recently-Snapshot', '.Trash-1000'):
            sub = os.path.join(self.dir, d)
            os.makedirs(sub, exist_ok=True)
            with open(os.path.join(sub, '旧文件.txt'), 'w') as f:
                f.write('x')
        items, _ = engine.scan(self.dir, include_dirs=True)
        names = [i['name'] for i in items]
        self.assertIn('正常.txt', names)
        for d in ('#recycle', '@eaDir', '@Recently-Snapshot', '.Trash-1000'):
            self.assertNotIn(d, names, '不递归时也要跳过 ' + d)
        items2, _ = engine.scan(self.dir, recursive=True, include_dirs=True)
        self.assertEqual([i['name'] for i in items2], ['正常.txt'],
                         '递归时这些目录里的文件也不能进清单')

    def test_dir_only_lists_only_directories(self):  # modified
        """筛选器「文件夹」：只列目录，且不影响默认扫描行为。"""  # modified
        self.make('a.txt', 'x')  # modified
        self.make('b.mp4', 'x')  # modified
        os.makedirs(os.path.join(self.dir, '子目录'))  # modified
        items, _ = engine.scan(self.dir, dir_only=True)  # modified
        self.assertEqual([i['name'] for i in items], ['子目录'])  # modified
        self.assertTrue(all(i['is_dir'] for i in items))  # modified
        items2, _ = engine.scan(self.dir)  # modified
        self.assertIn('a.txt', [i['name'] for i in items2])  # modified
        self.assertNotIn('子目录', [i['name'] for i in items2])  # modified

    def test_include_dirs_nested_needs_recursive(self):  # modified
        """「包含文件夹」只列当层；子文件夹里的子文件夹要开「含子目录」才遍历。"""
        os.makedirs(os.path.join(self.dir, '甲', '乙', '丙'))
        items, _ = engine.scan(self.dir, include_dirs=True)
        self.assertEqual([i['name'] for i in items], ['甲'],
                         '不递归时只列当前层文件夹')
        items2, _ = engine.scan(self.dir, recursive=True, include_dirs=True)
        self.assertEqual([(i['name'], i['is_dir']) for i in items2],
                         [('甲', True), ('乙', True), ('丙', True)],
                         '递归 + 包含文件夹 要列出每一层子文件夹')

    def test_template_ctime_still_filled(self):  # modified
        """预览优化：{ctime} 改成按需 stat（几万行时不再每行都取创建时间），取值仍要正确。"""
        from core import rules  # modified
        self.make('报告.docx', 'x')  # modified
        items, _ = engine.scan(self.dir)  # modified
        en = {k: False for k in rules.default_enabled()}  # modified
        en['template'] = True  # modified
        pa = rules.default_params()  # modified
        pa['template'] = {'template': '{ctime}_报告'}  # modified
        rows = engine.build_preview(items, enabled=en, params=pa, sort_by='name')  # modified
        self.assertEqual(len(rows), 1)  # modified
        self.assertRegex(rows[0]['new_name'], r'^\d{4}-\d{2}-\d{2}_报告\.docx$')  # modified

    def test_dir_conflict_only_when_inner_pending(self):  # modified
        """目录冲突只由「内部还有真正待改的条目」触发；内部都无变化时目录可改。"""
        from core import rules  # modified
        en = {k: False for k in rules.default_enabled()}  # modified
        en['t2s'] = True  # modified
        pa = rules.default_params()  # modified
        # 内部文件仍待改（檔案 -> 档案）：目录与文件都待改，目录应判冲突
        deep = os.path.join(self.dir, '舊目錄', '舊檔')  # modified
        os.makedirs(deep)  # modified
        self.make(os.path.join('舊目錄', '舊檔', '檔案.txt'), 'x')  # modified
        items, _ = engine.scan(self.dir, recursive=True, include_dirs=True)  # modified
        rows = engine.build_preview(items, enabled=en, params=pa, sort_by='name')  # modified
        by = {r['old_name']: r for r in rows}  # modified
        self.assertEqual(by['檔案.txt']['status'], 'ok')  # modified
        self.assertEqual(by['舊檔']['status'], 'conflict')  # modified
        self.assertEqual(by['舊目錄']['status'], 'conflict')  # modified
        self.assertIn('待改', by['舊檔']['reason'])  # modified
        # 内部文件已规范（档案.txt 不再变化）：目录应可改，不能被无变化的内部条目挡住
        os.makedirs(os.path.join(self.dir, '舊資料'))  # modified
        self.make(os.path.join('舊資料', '档案.txt'), 'x')  # modified
        items2, _ = engine.scan(self.dir, recursive=True, include_dirs=True)  # modified
        rows2 = engine.build_preview(items2, enabled=en, params=pa, sort_by='name')  # modified
        by2 = {r['old_name']: r for r in rows2}  # modified
        self.assertEqual(by2['档案.txt']['status'], 'unchanged')  # modified
        self.assertEqual(by2['舊資料']['status'], 'ok')  # modified
        self.assertEqual(by2['舊資料']['new_name'], '旧资料')  # modified

    def test_duplicate_source_is_skipped(self):
        src = self.make('A.txt', 'A')
        res = engine.execute(self.dir, [
            {'src': src, 'new_name': 'B.txt'},
            {'src': src, 'new_name': 'C.txt'},
        ])
        self.assertEqual(res['done'], 1, res)
        self.assertEqual(len(res['skipped']), 1, res)
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'B.txt')))
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'C.txt')))


    def test_global_trust_allows_non_system_drive(self):
        """modified: 勾了「除系统盘外全部允许」后，非系统盘目录免授权。"""
        def set_cfg(trust_all, roots):
            with engine.config_lock():
                cfg = engine.load_config()
                cfg['trust_non_system_drives'] = trust_all
                cfg['trusted_roots'] = roots
                engine.save_config(cfg)

        drive = os.path.splitdrive(os.path.abspath(self.ROOT))[0]
        set_cfg(True, [])
        try:
            with mock.patch.object(engine, '_system_drive', return_value='z:'):
                ok, why = engine.check_root_allowed(self.ROOT)
            self.assertTrue(ok, why)
            # 同一路径，把它所在盘当作系统盘 → 仍然要求显式授权
            with mock.patch.object(engine, '_system_drive',
                                   return_value=drive.lower()):
                ok2, why2 = engine.check_root_allowed(self.ROOT)
            self.assertFalse(ok2)
            self.assertIn('尚未授权', why2)
        finally:
            set_cfg(False, [self.ROOT])

    def test_global_trust_allows_execute(self):
        """modified: 全局放行后，执行阶段不能再以「尚未授权」整批跳过。"""
        src = self.make('待改名 副本.txt', 'x')
        with engine.config_lock():
            cfg = engine.load_config()
            cfg['trust_non_system_drives'] = True
            cfg['trusted_roots'] = []
            engine.save_config(cfg)
        try:
            with mock.patch.object(engine, '_system_drive', return_value='z:'):
                res = engine.execute(self.dir,
                                     [{'src': src, 'new_name': '待改名.txt'}])
            self.assertEqual(res.get('done'), 1, res)
            self.assertTrue(os.path.exists(os.path.join(self.dir, '待改名.txt')))
        finally:
            with engine.config_lock():
                cfg = engine.load_config()
                cfg['trust_non_system_drives'] = False
                cfg['trusted_roots'] = [self.ROOT]
                engine.save_config(cfg)

    def test_global_trust_keeps_system_dirs_blocked(self):
        """modified: 全局放行不能连系统目录一起放开。"""
        win = os.environ.get('SystemRoot', r'C:\Windows')
        target = os.path.join(win, 'System32')
        if not os.path.isdir(target):
            self.skipTest('本机没有 System32')
        with engine.config_lock():
            cfg = engine.load_config()
            cfg['trust_non_system_drives'] = True
            cfg['trusted_roots'] = []
            engine.save_config(cfg)
        try:
            # 假装系统目录在非系统盘，验证黑名单优先于盘符放宽
            with mock.patch.object(engine, '_system_drive', return_value='z:'):
                ok, why = engine.check_root_allowed(target)
            self.assertFalse(ok)
            self.assertIn('系统目录', why)
        finally:
            with engine.config_lock():
                cfg = engine.load_config()
                cfg['trust_non_system_drives'] = False
                cfg['trusted_roots'] = [self.ROOT]
                engine.save_config(cfg)


if __name__ == '__main__':
    unittest.main(verbosity=2)
