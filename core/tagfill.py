# -*- coding: utf-8 -*-
"""从音乐文件名推断标签（标题 / 歌手），并清理下载命名里常见的尾巴。

只给建议，不直接写盘；写盘走 tagfix 的批次、校验与回滚（create 模式可新增缺失字段）。

命名习惯参考（实测常见）：
- 「歌手 - 歌名」带空格（QQ音乐 / 网易云 / 酷狗桌面版默认）
- 「歌名-歌手-数字-数字」不带空格（部分下载站，如 静夜思-李白-886612-320）
- 「01. 歌名」「1-02 歌名」「01 歌名」带序号前缀
- 尾部常见 `[320K]`、`(128kbps)`、`-886612-320`、`_无损` 等下载尾巴
"""
import os
import re

# 前缀序号：1-02 / [01] / (01) / 01. / 01、 / 01- / 01 空格
_PREFIX_PATTERNS = (
    re.compile(r'^\s*\d{1,2}\s*[-_.]\s*\d{1,2}\s*[-_.、\s]+'),      # 1-02 歌名
    re.compile(r'^\s*(?:\[\d{1,3}\]|\(\d{1,3}\))\s*'),
    re.compile(r'^\s*\d{1,3}\s*[.、\)\]_\-]\s*'),
    re.compile(r'^\s*\d{1,3}\s+'),
)

# 尾部下载尾巴：码率括号 / 码率后缀 / 纯数字段（-886612-320）/ 副本字样
_TAIL_PATTERNS = (
    re.compile(r'\s*[\(\[（【]\s*(?:\d{2,4}\s*kbps|\d{2,4}\s*k|HQ|SQ|无损|标准|高品|流畅)'
               r'\s*[\)\]）】]\s*$', re.I),
    re.compile(r'\s*[-_]\s*(?:\d{2,4}\s*kbps|\d{2,4}\s*k)\s*$', re.I),
    re.compile(r'(?:\s*[-_]\s*\d{3,})+\s*$'),
    re.compile(r'\s*[-_]\s*(?:副本|copy)\s*$', re.I),
)

_SPLIT_RE = re.compile(r'\s*[-–—_]\s*')
_SPACED_DASH_RE = re.compile(r'\s[-–—_]\s')
_GENERIC_NAME_RE = re.compile(
    r'^(?:track|audio|song|music|untitled|unknown|file|new|未知|未命名|音频|音乐)'
    r'[\s_.\-]*\d*$', re.I)


def clean_tail(text):
    """去掉字符串末尾的下载尾巴（码率标记、纯数字段、副本），无变化原样返回。"""
    s = str(text or '').strip()
    for _ in range(4):
        changed = False
        for rx in _TAIL_PATTERNS:
            t = rx.sub('', s)
            if t != s and t.strip():
                s = t.strip()
                changed = True
                break
        if not changed:
            break
    return s


def _strip_prefix(s):
    for _ in range(3):
        changed = False
        for rx in _PREFIX_PATTERNS:
            t = rx.sub('', s, count=1)
            if t != s and t.strip():
                s = t.strip()
                changed = True
                break
        if not changed:
            break
    return s


def parse_name(name, meta=None):
    """从文件名推断 {'title': ..., 'artist': ...}；认不出返回 {}。

    同时传入已有 meta 时用已有标题/歌手消歧（如已有歌手=周杰伦，则「周杰伦 - 晴天」
    的另一半一定是标题）。两边都空时：带空格的连字符按「歌手 - 歌名」，
    不带空格的按「歌名-歌手」（兼容 静夜思-李白-886612-320）。
    """
    stem = os.path.splitext(os.path.basename(str(name or '')))[0].strip()
    if not stem:
        return {}
    s = clean_tail(_strip_prefix(stem))
    if not s:
        return {}
    spaced = bool(_SPACED_DASH_RE.search(s))
    parts = [p.strip() for p in _SPLIT_RE.split(s) if p.strip()]
    while len(parts) > 1 and parts[-1].isdigit():
        parts.pop()
    if not parts:
        return {}
    meta = meta or {}
    title = artist = ''
    if len(parts) >= 2:
        a, b = parts[0], parts[1]
        cur_artist = str(meta.get('artist') or '').strip()
        cur_title = str(meta.get('title') or '').strip()
        if cur_artist and cur_artist == a:
            artist, title = a, b
        elif cur_artist and cur_artist == b:
            artist, title = b, a
        elif cur_title and cur_title == b:
            title, artist = b, a
        elif cur_title and cur_title == a:
            title, artist = a, b
        elif spaced:
            artist, title = a, b
        else:
            title, artist = a, b
    else:
        single = parts[0]
        # 单段且像「track01 / audio / 未知」这种流水名，不当标题
        if not single.isdigit() and not _GENERIC_NAME_RE.match(single):
            title = single
    out = {}
    if title:
        out['title'] = title
    if artist:
        out['artist'] = artist
    return out


def suggest(name, meta):
    """返回 {字段: 建议新值}：只含「空字段可从文件名补出」或「现有值带下载尾巴可清理」。"""
    meta = meta or {}
    parsed = parse_name(name, meta)
    out = {}
    for key in ('title', 'artist'):
        cur = str(meta.get(key) or '').strip()
        if not cur:
            v = parsed.get(key, '')
            if v:
                out[key] = v
        else:
            cleaned = clean_tail(cur)
            if cleaned and cleaned != cur:
                out[key] = cleaned
    return out
