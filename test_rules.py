# -*- coding: utf-8 -*-
"""规则层单元回归：中文数字、日期、清洗、参数边界与空名保护。"""
import sys
import os
import unicodedata  # modified: NFC 匹配测试
import unittest

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from core import cn_num, rules, text_norm, validate  # noqa: E402


def one(rule_id, text, params=None, ctx=None):
    enabled = {r['id']: r['id'] == rule_id for r in rules.RULES}
    p = rules.default_params()
    p[rule_id].update(params or {})
    # modified: 用 is None 判断，空的 {} 也是有效 ctx，规则会往里写 errors
    return rules.apply_pipeline(text, enabled, p, ctx if ctx is not None else {})[0]


class CnNumTest(unittest.TestCase):
    def test_compound_years(self):
        for src, want in [('二〇二〇年', '2020年'), ('一九一九年', '1919年'),
                          ('二〇二六年一月五日', '2026年1月5日')]:
            self.assertEqual(cn_num.convert_text(src)[0], want, src)

    def test_idioms_not_half_transformed(self):
        for text in ('一五一十', '一二三百', '观点一', '重点二'):
            self.assertEqual(cn_num.convert_text(text)[0], text)

    def test_big_unit_idiom(self):
        self.assertEqual(cn_num.convert_text('亿万富翁')[0], '亿万富翁')
        self.assertEqual(cn_num.convert_text('十万八千里')[0], '108000里')
        self.assertIsNone(cn_num.parse('亿万'))

    def test_bad_sentence_rejected(self):
        for text in ('一万二零三', '一百零十', '一万万'):
            self.assertEqual(cn_num.convert_text(text)[0], text)


class DateTest(unittest.TestCase):
    def test_false_month(self):
        self.assertEqual(one('date_front', '会议2026年10个项目', {'style': 'dash'}),
                         '会议2026年10个项目')
        self.assertEqual(one('date_front', '会议2026年度10大新闻', {'style': 'dash'}),
                         '会议2026年度10大新闻')

    def test_day_not_orphan(self):
        self.assertEqual(one('date_front', '会议2026年10月29日9时', {'style': 'dash'},
                             {'year': 2026}),
                         '2026-10-29_会议 9时')

    def test_invalid_date_unchanged(self):
        for text in ('2026年2月29日', '2026年13月5日', '20260229'):
            self.assertEqual(one('date_front', text, {'style': 'dash'}, {'year': 2026}),
                             text)

    def test_earliest_date(self):
        self.assertEqual(one('date_front', '10月29日会议2026年1月5日', {'style': 'dash'},
                             {'year': 2026}),
                         '2026-10-29_会议2026年1月5日')


class CleanBoundaryTest(unittest.TestCase):
    def test_structural_separator_kept(self):
        self.assertEqual(one('clean', '会议记录10:30', {'level': 'normal'}),
                         '会议记录10-30')
        self.assertEqual(one('clean', 'a|b方案', {'level': 'normal'}), 'a-b方案')

    # modified: 中文全角标点是规范写法，默认不转半角；关掉开关才回到旧行为
    def test_keep_cjk_punct_default_on(self):
        name = '桂药监党〔2026〕8号（关于调整局领导分工的通知）'
        for lv in ('off', 'normal', 'aggressive'):
            self.assertEqual(one('clean', name, {'level': lv}), name, lv)
        # 顿号、书名号、间隔号、间隔点同样要留住
        self.assertEqual(one('clean', '约翰·史密斯，通知【草稿】《试行》', {'level': 'normal'}),
                         '约翰·史密斯，通知【草稿】《试行》')

    def test_keep_cjk_punct_can_be_turned_off(self):
        # 关掉后回到旧行为：（）转半角、〔〕与·被删
        out = one('clean', '桂药监党〔2026〕8号（关于分工的通知）',
                  {'level': 'normal', 'keep_cjk_punct': False})
        self.assertEqual(out, '桂药监党20268号(关于分工的通知)')
        self.assertEqual(one('clean', '报告（试行）',
                            {'level': 'aggressive', 'keep_cjk_punct': False}),
                         '报告(试行)')

    def test_cjk_punct_not_mistaken_for_decor_or_illegal(self):
        # 全角冒号/问号若转成半角会撞上 Windows 非法字符，保留反而更安全
        self.assertEqual(one('clean', '会议：纪要？', {'level': 'normal'}), '会议：纪要？')
        # 装饰符仍要清掉，不在中文标点集合里
        self.assertEqual(one('clean', '报告★重点', {'level': 'normal'}), '报告重点')

    def test_slash_date_not_glued(self):
        enabled = rules.default_enabled()
        p = rules.default_params()
        out = rules.apply_pipeline('会议2026／1／5', enabled, p, {'year': 2026})[0]
        self.assertEqual(out, '2026-01-05_会议')

    def test_default_boundary_matches_after_clean(self):
        enabled = {r['id']: r['id'] in ('clean', 'boundary') for r in rules.RULES}
        p = rules.default_params()
        self.assertEqual(rules.apply_pipeline('会议纪要 - 2026年度 - 草稿', enabled, p, {})[0],
                         '会议纪要')

    def test_empty_results_fall_back(self):
        self.assertEqual(one('boundary', ' - 报告', {'sep': ' - ', 'mode': 'keep_before'}),
                         ' - 报告')
        self.assertEqual(one('template', '报告', {'template': '{date}'}), '报告')
        self.assertEqual(one('insert_del', '报告', {'mode': 'delete', 'count': 999}), '报告')


class ParamTest(unittest.TestCase):
    # modified: B2 —— {parent:N} 取上 N 层目录名；越界返回空，不能报错
    def test_template_parent_depth(self):
        ctx = {'parents': ['培训', '药监局', '2026年', '资料']}
        self.assertEqual(one('template', 'a', {'template': '{parent:1}_{name}'}, ctx),
                         '培训_a')
        self.assertEqual(one('template', 'a', {'template': '{parent:2}_{name}'}, ctx),
                         '药监局_a')
        self.assertEqual(one('template', 'a', {'template': '{parent:4}_{name}'}, ctx),
                         '资料_a')
        # 越界返回空，不报错、不留 :N 残渣（单测只跑 template 一条规则，
        # 真实链路由 trim 收掉前导下划线）
        self.assertEqual(one('template', 'a', {'template': '{parent:9}'}, ctx), 'a')
        # 老的 {parent}/{grandparent} 不能被参数化版本吃掉
        ctx2 = {'parents': ['培训', '药监局'], 'parent': '培训', 'grandparent': '药监局'}
        self.assertEqual(one('template', 'a', {'template': '{parent}-{grandparent}'}, ctx2),
                         '培训-药监局')

    # modified: B1 —— 随机占位符，长度与字符集要对，且要防超长
    def test_template_random_placeholders(self):
        self.assertRegex(one('template', 'a', {'template': '{rand:6}'}), r'^\d{6}$')
        self.assertRegex(one('template', 'a', {'template': '{rand_alpha:5}'}), r'^[a-z]{5}$')
        self.assertEqual(len(one('template', 'a', {'template': '{rand}'})), 4, '默认 4 位')
        # 上限 12 位，防止 {rand:9999} 造出超长文件名
        self.assertEqual(len(one('template', 'a', {'template': '{rand:9999}'})), 12)
        self.assertEqual(len(one('template', 'a', {'template': '{rand_alpha:0}'})), 1)

    def test_truncate_uses_keep_not_delete_count(self):
        self.assertEqual(one('insert_del', '关于印发的通知', {'mode': 'truncate'}),
                         '关于印发的通知')
        self.assertEqual(one('insert_del', '关于印发的通知',
                             {'mode': 'truncate', 'keep': 4}), '关于印发')

    def test_regex_literal_backslash(self):
        out = one('regex', 'abc', {'pattern': 'b', 'repl': r'C:\temp'})
        self.assertEqual(out, r'aC:\tempc')       # 字面反斜杠，不是 TAB
        self.assertNotIn('\t', out)
        self.assertFalse(validate.check(out)[0])  # 由最终文件名校验负责拦下非法 \

    def test_regex_nfc_match_keeps_original_codepoints(self):
        # modified: NFD 文件名 + NFC 查找串：视觉相同但码位不同，要能命中。
        nfd = 'cafe\u0301报告'          # e + 组合重音符（NFD）
        self.assertNotEqual(nfd, unicodedata.normalize('NFC', nfd))
        out = one('regex', nfd, {'pattern': 'café', 'repl': '咖啡'})
        self.assertEqual(out, '咖啡报告')
        # 命中点之外的部分仍是原始码位：改的是 ASCII 段时用 NFD 原文验证不丢字
        nfd2 = 'cafe\u0301 报告'
        out2 = one('regex', nfd2, {'pattern': 'cafe', 'repl': 'CAFE'})
        self.assertEqual(out2, 'CAFE\u0301 报告')
        self.assertEqual(out2, unicodedata.normalize('NFD', out2))
        # 原文本来就是 NFC 时行为不变
        self.assertEqual(one('regex', 'café报告', {'pattern': 'café', 'repl': '咖啡'}),
                         '咖啡报告')

    def test_regex_nfc_fallback_refuses_struct_patterns(self):
        # modified: NFD 化会拆散字符，落在字符类/量词里语义会变，必须拒绝回退
        nfd = 'cafe\u0301报告'

        # 字符类：[é] NFD 化后变成 [e + 组合重音]，会把重音符留下
        ctx = {}
        out = one('regex', nfd, {'pattern': 'caf[é]', 'repl': 'CAFE'}, ctx)
        self.assertEqual(out, nfd, '含字符类的模式不能做 NFC 回退')
        self.assertNotIn('\u0301', out.replace(nfd, ''), '不应凭空产生组合重音')
        self.assertTrue(any('NFD' in e for e in ctx.get('errors', [])), '要给出提示')

        # 量词：é+ NFD 化后只有重音被重复
        ctx2 = {}
        out2 = one('regex', nfd, {'pattern': 'café+', 'repl': 'X'}, ctx2)
        self.assertEqual(out2, nfd, '含量词的模式不能做 NFC 回退')
        self.assertTrue(any('NFD' in e for e in ctx2.get('errors', [])), '要给出提示')

        # 纯字面量仍可回退（回归保护）
        self.assertEqual(one('regex', nfd, {'pattern': 'café', 'repl': '咖啡'}), '咖啡报告')

    def test_huge_digits_is_clamped(self):
        out = one('pad_num', '文件1', {'digits': 10 ** 9})
        self.assertEqual(out, '文件' + '0' * 9 + '1')

    def test_string_min_len_does_not_break_rule(self):
        self.assertEqual(one('cn_num', '一九九八年', {'min_per_len': '3'}), '1998年')

    def test_seq_negative_start_clamped(self):
        out = one('seq', '报告', {'start': -20, 'digits': 2}, {'index': 0, 'total': 1})
        self.assertEqual(out, '00_报告')

    def test_seq_share_group_uses_group_index(self):
        ctx = {'index': 3, 'group_index': 1, 'total': 9,
               'dir_index': 3, 'group_dir_index': 1, 'group_total_dir': 2,
               'group_total': 4}
        self.assertEqual(
            one('seq', '报告', {'start': 1, 'digits': 0, 'share_group': True}, ctx),
            '02_报告', '同主名组队要按组号取号')
        self.assertEqual(
            one('seq', '报告', {'start': 1, 'digits': 0, 'share_group': True,
                                'reset_per_dir': True}, ctx),
            '02_报告', '组队 + 按目录重排要用目录内组号')
        self.assertEqual(
            one('seq', '报告', {'start': 1, 'digits': 0}, ctx),
            '04_报告', '不开组队时仍按文件序号')


class ValidateTest(unittest.TestCase):
    def test_reserved_and_surrogate(self):
        for name in ('CLOCK$.txt', 'COM0.txt', 'CON.txt', 'CONIN$.txt'):
            self.assertFalse(validate.check(name)[0], name)
        ok, reason = validate.check('a\ud800b.txt')
        self.assertFalse(ok)
        self.assertIn('代理', reason)

    def test_text_norm_person_name_not_changed(self):
        # 名字用字不能被本地异体表或 zhconv 静默改写。
        self.assertEqual(text_norm.to_simplified('李喆王甯'), '李喆王甯')


class OrdinalSingleTest(unittest.TestCase):
    """2026-11-11：章节编号里的孤立单字可选转换（默认关闭，不破坏保守性）。"""

    SAMPLE = '新版GMP体系文件训练营第十一章质量控制与产品放行 第一部分'

    def test_default_keeps_conservative_behavior(self):
        out = one('cn_num', self.SAMPLE)
        self.assertIn('第11章', out)
        self.assertIn('第一部分', out)

    def test_enabled_converts_trailing_ordinal(self):
        out = one('cn_num', self.SAMPLE, {'ordinal_single': True})
        self.assertEqual(out, '新版GMP体系文件训练营第11章质量控制与产品放行 第1部分')

    def test_no_false_positives(self):
        for word in ('第一次', '第一时间', '一览表', '统一部署',
                     '第一反应', '一致性', '第一责任人', '万一'):
            self.assertEqual(one('cn_num', word, {'ordinal_single': True}), word)

    def test_unit_char_and_other_nouns(self):
        cases = [('第一部分', '第1部分'), ('第三章', '第3章'),
                 ('第十集', '第10集'), ('第二版', '第2版'),
                 ('第十章', '第10章'), ('第拾篇', '第10篇')]
        for src, want in cases:
            self.assertEqual(one('cn_num', src, {'ordinal_single': True}), want, src)

    def test_malformed_string_does_not_enable(self):
        self.assertEqual(one('cn_num', '第一部分', {'ordinal_single': 'false'}), '第一部分')

    def test_does_not_break_existing_channels(self):
        for src, want in [('第十一章', '第11章'), ('第一百一十章', '第110章'),
                          ('二〇二六年', '2026年'), ('一九九八', '1998')]:
            self.assertEqual(one('cn_num', src, {'ordinal_single': True}), want, src)


class RegexSpaceTest(unittest.TestCase):  # modified
    """查找替换必须能删空格：pattern 里的空格曾被 .strip() 吞掉。"""  # modified

    def test_literal_space_pattern(self):  # modified
        self.assertEqual(one('regex', '新版GMP 第九章 第一部分',  # modified
                             {'pattern': ' ', 'repl': ''}),  # modified
                         '新版GMP第九章第一部分')  # modified

    def test_whitespace_class_pattern(self):  # modified
        self.assertEqual(one('regex', 'A  B\tC',  # modified
                             {'pattern': r'\s+', 'repl': ''}), 'ABC')  # modified

    def test_multiple_spaces_as_pattern(self):  # modified
        self.assertEqual(one('regex', '甲  乙 丙',  # modified
                             {'pattern': '  ', 'repl': '-'}), '甲-乙 丙')  # modified

    def test_empty_pattern_still_disabled(self):  # modified
        self.assertEqual(one('regex', 'A B',  # modified
                             {'pattern': '', 'repl': 'X'}), 'A B')  # modified


class CleanLibTest(unittest.TestCase):  # modified
    """一键清理：删词后残留分隔符要收尾，整名都是词时保护原文件名。"""  # modified

    def setUp(self):  # modified
        import tempfile  # modified
        self.tmp = tempfile.mkdtemp()  # modified
        self._old = rules.NOISE_FILE  # modified
        rules.NOISE_FILE = os.path.join(self.tmp, 'noise.txt')  # modified
        rules.save_noise_words(['副本', '最终版', '训练营'])  # modified
        rules._NOISE_RE_CACHE.clear()  # modified

    def tearDown(self):  # modified
        import shutil  # modified
        rules.NOISE_FILE = self._old  # modified
        rules._NOISE_RE_CACHE.clear()  # modified
        shutil.rmtree(self.tmp, ignore_errors=True)  # modified

    def test_residue_separators_collapse(self):  # modified
        self.assertEqual(one('noise', '报告__副本__'), '报告')  # modified
        self.assertEqual(one('noise', '报告 - 副本 - 最终版'), '报告')  # modified

    def test_untouched_name_kept(self):  # modified
        self.assertEqual(one('noise', '模板A_B_C'), '模板A_B_C')  # modified

    def test_all_words_stripped_falls_back(self):  # modified
        self.assertEqual(one('noise', '副本'), '副本')  # modified

    def test_words_update_visible(self):  # modified
        """词库缓存要在 save 后立刻生效：删掉一个词，下次匹配就不该再删它。"""
        self.assertEqual(one('noise', '报告_最终版'), '报告')  # modified
        rules.save_noise_words(['副本'])  # modified
        self.assertEqual(one('noise', '报告_最终版'), '报告_最终版')  # modified

    def test_words_dedupe(self):  # modified
        got = rules.save_noise_words(['副本', '副本', 'Copy', 'copy', '  '])  # modified
        self.assertEqual(got, ['副本', 'Copy'])  # modified


if __name__ == '__main__':
    unittest.main(verbosity=2)
