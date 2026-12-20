# 照片 / 音乐文件改名：外部经验调研与落地（2026-12-20）

调研渠道：吾爱破解论坛、GitHub、专业摄影/音乐工具官网与博客。
关注点：**图片、音乐文件改名里「更聪明、更省心」的做法**，以及哪些适合「名符其实」当前「本地、纯标准库、可预览可回滚」的定位。

本轮已把其中 6 项低风险、高感知的做法直接落地（见文末「本轮落地」），其余按优先级列出建议，供后续取舍。

---

## 一、照片改名：外部经验

### 1. 时间来源分层与兜底（几乎所有工具都做）

- **EXIF 优先**：`DateTimeOriginal` → `DateTimeDigitized` → `DateTime`，已是本工具现状。
- **文件名时间**：微信/截图/聊天软件导出的图片常常没有 EXIF，时间只留在文件名里。
  - 微信：`mmexport<13位毫秒时间戳>`、`wx_camera_<13位时间戳>`、`microMsg.<13位时间戳>`、纯 13 位时间戳、`微信图片_YYYYMMDDHHMMSS`
    - 参考：[WechatMediaRenamer](https://github.com/greatbody/WechatMediaRenamer)、[13numsToDatetime](https://github.com/zhouzander/13numsToDatetime)、[photo-time-fixer](https://github.com/liuhedev/photo-time-fixer)、吾爱破解开源帖 [WechatMediaRenamer](https://www.52pojie.cn/thread-1671138-1-1.html)
  - 截图/手机相机：`Screenshot_2024-05-01-14-30-00`、`Screenshot_20240501-143000`、`IMG_20240501_081530`、`PXL_...`、`petal_...`
    - 参考：[photo-time-fixer](https://github.com/liuhedev/photo-time-fixer)、吾爱 [时间属性批量重命名文件工具](https://www.52pojie.cn/thread-2022988-1-26.html)（可识别文件名中的时间、视频录制/发布时间）
- **文件修改时间兜底**：最后手段；[SortPhotos](https://github.com/andrewning/sortphotos) 还会取「找到的最旧时间」，并可用 `--day-begins 4` 把凌晨 4 点前算作前一天。
- **关键人性化点**：用户必须看得出时间来自哪里。否则「全变成同一天」时不知道是 EXIF 没了还是读错了。
  - [Vow Photo Organizer](https://www.freeware1.com/Graphic-Apps/Gallery-and-Cataloging-Tools/XTO-Pty-Ltd/Vow-Photo-Organizer_95600.htm) 有 Check 页说明每一张的日期强弱；[PhotoRenamerS](https://play.google.com/store/apps/details?id=com.solution317.photorenamers) 用不同颜色标日志。

### 2. 按拍摄时间排序后再编号

- Photo Mechanic / Lightroom 改名模板的 `{seqn}` 按导入顺序编号；连拍/多机位混在一起时，顺序错，序号就没意义。
- [PhotoRenamerS](https://play.google.com/store/apps/details?id=com.solution317.photorenamers) 用 EXIF 亚秒值保留同秒连拍的先后，同秒文件加序号。[TidyMemo](https://github.com/agailloty/TidyMemo)、[Photo Renamer](https://github.com/bhavanaditya/photo-renamer) 都有「按拍摄时间编号、冲突自动加后缀」。

### 3. 时钟/时区偏差整批校正

- [shootShifter](https://www.softpedia.com/outlink.php?K=49a89aafcb225564db48acb600e73559&O=aHR0cHM6Ly9tYWN6ZW50cmlzY2guZGUvc2hvb3RTaGlmdGVyL2luZGV4LnBocA%3D%3D) 的卖点就是「相机之间时钟没同步」：整批 `+3 小时` 等平移，再统一重命名。
- 博客 [照片整理笔记](https://blog.hotine.wang/posts/电脑折腾/其他/照片整理笔记) 提到手机视频常见 8 小时时区偏差，需先修正时间再重命名。
- 稳妥做法：只在校正「用于命名的时间」，不改 EXIF/文件时间（零风险、可随时改回）；确实要改时间，是另一类会写文件的工具（[Attribute Changer](https://www.52pojie.cn/thread-2128170-1-6.html)、[批量校正照片修改时间为拍摄时间](https://www.52pojie.cn/thread-2089142-1-1.html)）。

### 4. 命名模板与规范

- 常见模板：`YYYYMMDD_HHMMSS`、`YYYY-MM-DD_HHMMSS_序号`、`{date}_{event}_{seq}`。
  - [Photo Renamer](https://github.com/bhavanaditya/photo-renamer) 支持 `{date}` `{time}` `{year}` `{month}` `{day}` `{n}` `{event}`；序号的位数可调（`--digits`）。
  - [Photo Mechanic 变量说明](https://camerabits.freshdesk.com/support/solutions/articles/48001252567-introduction-to-variables-in-photo-mechanic)、[Lightroom 重命名模板](https://helpx.adobe.com/cn/lightroom-cc/using/rename-files.html)：日期/计数/元数据/自定义文本自由组合。
  - [TidyMemo](https://github.com/agailloty/TidyMemo) 有「EXIF Explorer」，点一下字段就能插入命名模板。
- 实践共识：**日期放最前**才能按文件名排序就是时间顺序；序号补零定宽。

### 5. 成对/侧车文件一起改（照片类最重要的缺口）

- iPhone 实况照片：`IMG_1234.HEIC` + `IMG_1234.MOV` 同名；
- RAW+JPG 同名不同后缀；
- 侧车：`.xmp`、`.aae`、`.lrc`，以及视频的 `.srt`。
- 参考：[ordnung](https://github.com/pkgazmierczak/ordnung)（xmp 与照片同步改名、可保留 Live Photo 的 mov）、[Vow Photo Organizer](https://www.freeware1.com/Graphic-Apps/Gallery-and-Cataloging-Tools/XTO-Pty-Ltd/Vow-Photo-Organizer_95600.htm)（mov/RAW/AAE/XMP/GoPro 跟随照片同名）、[BatchRenamer](https://apps.apple.com/cn/app/batchrenamer/id6826559237?platform=mac)（XMP/AAE 跟照片、SRT/LRF/THM 跟视频）、[Live Photo Organizer](https://github.com/SCslope/livephoto-filter)、[shootShifter](https://www.softpedia.com/outlink.php?K=49a89aafcb225564db48acb600e73559&O=aHR0cHM6Ly9tYWN6ZW50cmlzY2guZGUvc2hvb3RTaGlmdGVyL2luZGV4LnBocA%3D%3D)。
- 本工具文件页已有「同主名组队」，但**照片页目前只扫图片扩展名**，同名 `.mov`/`.xmp` 不会跟着改；这是下一轮最值得补的一项。

### 6. 重名、重复与安全

- 重名：绝不覆盖，自动加 `-2`/`_1` 或序号（基本共识）。
- 重复内容：按哈希识别（[MediaSane](https://github.com/neoslab/mediasane) 用 SHA-256 + 时间预算；[Photo Renamer](https://github.com/magicsunday/photo-renamer) 支持字节相同与视觉近似去重；[Vow](https://www.freeware1.com/Graphic-Apps/Gallery-and-Cataloging-Tools/XTO-Pty-Ltd/Vow-Photo-Organizer_95600.htm) 内容哈希只留一份）。
- 本工具定位是改名不是删除，冲突只提示/加序号，不做自动删除，更安全。
- 另有「按年/月/相机目录归档」流派（[MediaReNamer](https://www.52pojie.cn/thread-1073928-1-1.html)、[SortPhotos](https://github.com/andrewning/sortphotos)）；属于移动文件+建目录，与本工具边界不同，暂不建议并入。

---

## 二、音乐文件改名：外部经验

### 1. 标签优先 + 缺项不制造脏名字

- [Mp3tag](https://hilfe.mp3tag.de/converters/rename-files) 用 `$num(%track%,2). %title%` 补零、按标签生成目录结构；支持 标签→文件名 与 文件名→标签 双向转换。
- [TagIt](https://github.com/tsiopoulostomas1-del/TagIt/)：批量填充「只填空字段」，**Library Health 面板**直接列出缺 AlbumArtist/Artist/Album/Title/Track#/Year/Genre 的数量并可点击筛选——先体检再动手，非常人性化。
- [Musort](https://github.com/tdeerenberg/Musort)：模板变量极多（disc、track_total、bitrate、samplerate、duration、filesize 等），支持 `-f disc.artist.title.album -s _`。
- [Codetta](https://github.com/gavndev/codetta/)：标签健康检查（专辑分裂、重复保留最佳副本）、「从文件名补标签」「粘贴曲目表」「把一首的标签复制给整张专」。
- 实践：多碟专辑统一带碟号，单碟不写碟号；曲目号固定 2 位（`01`）最利于车载/播放器排序。

### 2. 曲目号/碟号补零与多碟

- Mp3tag 文档：`$num(%track%,2)`；多碟可用 `1-01`、`2-01`，或 Plex 风格 `101`/`201`。
- 本次给模板加了通用补零 `{track:2}`、`{disc:2}`、`{seq:3}`，并补读四种格式的碟号：
  - MP3 `TPOS`
  - FLAC `DISCNUMBER`
  - M4A/MP4 `disk`（二进制 16+16 位，不是文本）
  - WMA `WM/PartOfSet`

### 3. 缺标签时的兜底与清理

- [Mp3tag 论坛](https://community.mp3tag.de/t/adding-leaving-zeroes-for-entire-tree/65391)、[文件名→标签指南](https://baoku.360.cn/News/1000000007288.html)：`01 - 歌手 - 歌名.mp3` 这类命名可批量抽回标签。
- 吾爱破解 [KW 歌曲名批量简单修改](https://www.52pojie.cn/thread-2085375-1-1.html)：酷狗等下载的文件名尾巴 `静夜思-李白-886612-320` 需要去掉，还支持 `歌手-歌名` 与 `歌名-歌手` 互换。
- 吾爱 [MP3 批量更名工具](https://www.52pojie.cn/thread-2064424-1-32.html)：按标签改 `歌手-歌名`，清理非法字符，目标已存在就跳过。
- 吾爱 [乱码音乐求助](https://www.52pojie.cn/forum.php?goto=nextoldset&mod=redirect&tid=2097809)：有标签的用标签，没标签的只能靠指纹识别（MusicBrainz Picard + AcoustID）。
- 老中文 MP3 把 GBK 塞进 ID3v2 0 号编码导致乱码，已在上轮标签修正里处理。
- 本次新增：**模板缺项时自动收拢多余分隔符**，避免 `{track}_{artist}_{title}` 缺前两项生成 `__稻香.m4a`（现在得到 `稻香.m4a`）。

### 4. 标签体检

- 受 TagIt / Codetta 启发：音乐扫描返回后给一行体检结果（无标签、缺标题、缺歌手、缺专辑、缺曲目、缺年份各多少），在底部常驻并写进扫描提示。
- 这不是改名本身，但能让人一眼发现「为什么有些歌改出来只有文件名」。

### 5. 暂不建议并入的方向

- MusicBrainz/AcoustID 指纹匹配、在线补封面/歌词：需联网+外部服务，破坏纯本地、零依赖、隐私定位。
- 自动移动文件进 `歌手/专辑/年份` 目录树：与改名工具边界不同，风险也更大。
- 写回标签/文件时间/EXIF 时间：会改文件内容，属于另一类工具；标签修正（繁→简）已是单独弹窗并带日志回滚，保持谨慎。

---

## 三、本轮落地（已实现）

| 页面 | 改动 | 对应外部做法 |
|---|---|---|
| 照片 | 时间来源分级：EXIF → 文件名（`mmexport`/`wx_camera`/`microMsg`/`微信图片`/`Screenshot`/`IMG_`/`VID_`/`PXL_`/`petal_`/通用日期时间）→ 文件时间 | WechatMediaRenamer、photo-time-fixer、MediaSane、SortPhotos |
| 照片 | 列表按拍摄时间排序后再编 `{seq}`，连拍/多机位顺序即真实拍摄先后 | PhotoRenamerS、Photo Mechanic 实践 |
| 照片 | 工具栏「时差(分)」整批校正，±7 天，记忆设置；只影响新名字与显示，不改文件时间 | shootShifter、照片整理笔记 |
| 照片 | 元信息标明来源：「（文件名时间）」「无拍摄时间（用文件时间 …）」；只有纯 mtime 才标黄；底部统计非 EXIF 来源数量 | Vow Check 页、PhotoRenamerS 日志 |
| 音乐 | 模板支持 `{key:N}` 补零（`{track:2}` 等）；新增 `{disc}` `{genre}` `{album_artist}` 变量 | Mp3tag `$num`、Musort |
| 音乐 | 四种格式读取碟号（TPOS / DISCNUMBER / MP4 disk / WM/PartOfSet） | Mp3tag 多碟实践 |
| 音乐 | 标签缺项时不留脏分隔符（`__稻香` → `稻香`、`05_ - 稻香` → `05_稻香`） | TagIt 只填空字段的整洁取向 |
| 音乐 | 扫描后「标签体检」：无标签/缺标题/缺歌手/缺专辑/缺曲目/缺年份统计，常驻底部并进提示 | TagIt Library Health、Codetta |
| 音乐 | 界面文案更新为实际支持 MP3/FLAC/M4A/WMA | 修正旧文案 |
| 公共 | 模板变量补零语法同样适用于照片 `{seq:3}` | Photo Mechanic 计数补零 |

涉及文件：`core/exif.py`、`core/id3.py`、`app.py`、`web/index.html`、`test_exif.py`、`test_id3.py`、`test_tagfix.py`、`test_frontend.js`。

---

## 四、后续建议（按性价比排序）

### P1（下一轮优先）

1. **照片页同名关联文件联动**：扫描时附带同名 `.mov/.mp4`（实况照片）、`.xmp/.aae`（侧车）、`.lrc` 等，照片改名时一并给出同名新名（可加勾选开关，默认随照片）。几乎所有照片整理工具都有，本工具文件页已有同主名组队可借鉴。
2. **HEIC/HEIF 与 RAW 的 EXIF 时间**：`PHOTO_EXT` 已含 `heic/heif/tif/tiff/webp/bmp`，但目前 `core/exif.py` 只解析 JPEG/PNG；iPhone 的 HEIC 拍的照片只能靠 mtime（除非文件名有时间）。至少先补 TIFF/WebP 的 EXIF 读，HEIC 需解析 ISO BMFF 的 `meta/iinf/iloc`，建议拿到真实样本后做。
3. **音乐页「从文件名补全标签」/清理下载尾巴**：把 `01 - 歌手 - 歌名`、`歌名-歌手-886612-320` 等批量写回标签或清理文件名（Mp3tag Filename→Tag；吾爱两个帖子的核心痛点）。需扩展 `core/tagfix.py` 写标题/歌手/曲目等字段，沿用预览+journal 回滚。
4. **音频格式补齐**：`AUDIO_EXT` 列了 `ogg/wav`，但读取只支持 MP3/FLAC/M4A/WMA，这两类目前恒显示「无标签」；要么补读 OGG Vorbis Comment / WAV 的 ID3 chunk，要么先从扩展名列表移除并在提示里说明。

### P2（可选）

5. 照片连拍亚秒顺序：读 EXIF `SubSecTimeOriginal`，同秒连拍按亚秒排（PhotoRenamerS 做法）。
6. 内容重复检测（大小+哈希）只做标记与提示，不自动删除（MediaSane/Vow 思路，需注意大目录耗时，可只对同大小文件算哈希）。
7. 照片/音乐页「导出主名/导入主名」，与文件页对齐。
8. 音乐页按专辑/碟/曲目排序或分组，避免不同专辑的曲目号混排。
9. 照片「按目录树归档」模式（年/月或相机型号）——若做了会改变目录结构，建议单独入口、默认关。

---

## 五、参考链接汇总

- 吾爱破解：[WechatMediaRenamer 开源贴](https://www.52pojie.cn/thread-1671138-1-1.html) · [时间属性批量重命名文件工具](https://www.52pojie.cn/thread-2022988-1-26.html) · [MediaReNamer 媒体整理](https://www.52pojie.cn/thread-1073928-1-1.html) · [KW 歌曲名批量修改](https://www.52pojie.cn/thread-2085375-1-1.html) · [MP3 批量更名工具](https://www.52pojie.cn/thread-2064424-1-32.html) · [乱码音乐求助](https://www.52pojie.cn/forum.php?goto=nextoldset&mod=redirect&tid=2097809) · [QphotoRenamer](https://www.52pojie.org/thread-73184-1-29.html) · [Attribute Changer](https://www.52pojie.cn/thread-2128170-1-6.html)
- GitHub：[WechatMediaRenamer](https://github.com/greatbody/WechatMediaRenamer) · [13numsToDatetime](https://github.com/zhouzander/13numsToDatetime) · [photo-time-fixer](https://github.com/liuhedev/photo-time-fixer) · [photo-renamer](https://github.com/bhavanaditya/photo-renamer) · [TidyMemo](https://github.com/agailloty/TidyMemo) · [SortPhotos](https://github.com/andrewning/sortphotos) · [MediaSane](https://github.com/neoslab/mediasane) · [ordnung](https://github.com/pkgazmierczak/ordnung) · [Musort](https://github.com/tdeerenberg/Musort) · [TagIt](https://github.com/tsiopoulostomas1-del/TagIt/) · [Codetta](https://github.com/gavndev/codetta/) · [musicrename](https://github.com/mfinelli/musicrename/)
- 文档/博客：[Mp3tag Rename Files](https://hilfe.mp3tag.de/converters/rename-files) · [Mp3tag 自动编号](https://help.mp3tag.de/converters/auto-numbering/) · [MusicBrainz Picard](https://picard.musicbrainz.org/?l=zh_Hans) · [Lightroom 重命名](https://helpx.adobe.com/cn/lightroom-cc/using/rename-files.html) · [Photo Mechanic 变量](https://camerabits.freshdesk.com/support/solutions/articles/48001252567-introduction-to-variables-in-photo-mechanic) · [照片整理笔记](https://blog.hotine.wang/posts/电脑折腾/其他/照片整理笔记) · [Vow Photo Organizer](https://www.freeware1.com/Graphic-Apps/Gallery-and-Cataloging-Tools/XTO-Pty-Ltd/Vow-Photo-Organizer_95600.htm) · [BatchRenamer](https://apps.apple.com/cn/app/batchrenamer/id6826559237?platform=mac)

---

## 六、落地进展（2026-12-20 晚，1.6.0）

上面 P1 的 1~4 项已经全部落地并推送（提交 902feb5 / 4069cae）：

1. **随行文件联动**：照片页同名 `.mov`（实况）/ `.xmp` / `.aae` 挂到主图并一起改名（保留各自扩展名）。
2. **EXIF 扩展**：TIFF、WebP（VP8X/VP8/VP8L + EXIF 块）、HEIC（iinf/iloc + ispe）已支持读取。
3. **音乐「补全标签」**：修正标签弹窗新增「按文件名补全 / 清理尾巴」模式（`core/tagfill.py`），
   可写回缺失的 标题/歌手 并清理 `[320K]`、`-886612-320` 之类尾巴，含进度条与整批回滚。
4. **OGG / WAV**：已支持读取（Vorbis/Opus 注释头、WAV LIST/INFO 与 id3 块），只读不改写。

另外顺手完成：标签修正进度条 + 异步任务 + 每秒增量落盘（中断可查/可回滚）、
M4A 尾部非标准数据兼容（真实 12 个 Beyond 专辑文件已补修）。
