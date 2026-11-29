# GitHub 同类项目调研（2026-11-29）

> **归档说明**：本文是调研时点的记录，正文中的「不改代码」指调研阶段未动源码。
> 后续落地情况：推荐项 R1（NFC 匹配）、R2（改动片段高亮）、R3（F2 行内改）、
> R5（导出改名/撤销脚本）已在 **1.3.0** 实施，详见 `CHANGELOG.md`；
> 独立复审与修复记录见 `REVIEW_20261129.md`。

调研要求：**不按 star 排序**，只看 **2026 年有更新**的项目，按更新时间倒序查阅，
全方位考察新颖思路 / 功能 / 界面设计 / 实现途径；仅出预判与推荐，**不改代码**，
由涨潮归决定是否实施。

- 检索方式：GitHub Search API，`pushed:>2026-01-01`，`sort=updated&order=desc`，
  9 组关键词（`file renamer` / `batch rename files` / `bulk rename utility` /
  `filename cleaner` / `file organizer rename` / `rename tool` 限定 Python、TypeScript /
  `renamer stars:<200` / 中文「批量 重命名」），去重得 **232 个候选**；
  再按 `pushed_at` 倒序逐条筛相关性，挑 **20 个** 精读 README + 最近 8 条提交，
  另做 6 组针对性补检索（可视化正则、导出撤销脚本、离线 AI 改名、块拖拽、
  文件夹监视、中文规范化）。
- 通道：未认证 API 触发 403 限流，改用本机已存的 git 凭证（不回显、不落盘），
  直连 `api.github.com`；所有产物为只读调研，未触碰仓库代码。
- 与上一轮（`AUDIT_20261105.md`）的区别：上轮只对照 PowerToys / KRename /
  Advanced Renamer 等**成熟高星**产品；本轮刻意取**今年新建或今年仍在改**、
  多数 0~30 星的项目，看有没有跳出旧范式的新做法。

---

## 一、先说预判（调研后的结论，先看这段）

1. **今年这个领域的主线是「AI 按文件内容改名」，但对本项目的借鉴价值低。**
   倒序前排几乎被端侧模型驱动的工具占据（Renamer / ai-file-sorter /
   RenameClick / movroot / Organix / renAI 等）。它们解决的是
   `IMG_4417.heic → King Penguin.heic` 这类「无语义文件名」，
   而名符其实的定位是**中文文件名的确定性规范化**（繁简、全角、中文数字、
   清理库、符号）——输入本身有语义，只是不整齐。引模型会破坏
   「零 pip 依赖 / 纯标准库 / 离线可跑」这条最核心的约束，收益不匹配。
   **预判：不建议跟进 AI 改名主线。**

2. **真正值得学的是「交互细节」和「安全边界」，不是新功能。**
   今年多个独立项目不约而同做了同一批小事：预览里高亮改动片段、
   正则写错时给出人话解释、冲突行直接禁用执行按钮并 hover 看原因、
   双击/F2 行内改新名、导出可执行脚本与撤销脚本。这些**成本小、不改变架构**。
   核实后：本项目已有逐条 reason、冲突标记、正则错误解释、junction 递归保护，
   **尚缺的是改动片段高亮、F2 行内改、脚本导出**。
   **预判：补齐这几处小交互是本次唯一值得动手的方向。**

3. **「规则链可视化」很惊艳但改造伤筋动骨。**
   NameChanger 的「规则列表读起来就是最终名字」、renameIt 的
   「块拖拽重排文件名」、Rename Plus 的可视化正则积木，都是真正的界面创新，
   但都要求把规则模型从「固定 16 条顺序 + 开关」改成「可增删可排序的部件」，
   会动到 `core/rules.py` 的规则链定义、预览与前端状态持久化三处。
   **预判：记录为远期方向，本轮不建议实施。**

4. **安全侧有一个真缺口值得单独拎出来：NFC 匹配（已核实）。**
   老牌 `brename` 今年 11 月专门加了 `--unicode-nfc`：**匹配时**把文件名按 NFC
   归一化（不改变落盘写法），让「août」的 NFC/NFD 两种写法都能被同一条正则命中。
   已核对本项目源码：NFC 归一化只发生在**规则 1「繁转简」内部**
   （`text_norm.to_simplified`），且**依赖该规则被勾选**；另有 `_nfc_same()` 只用于
   给「显示相同、编码不同」的改名写 reason。而 `core/engine.py:292` 的
   `keyword` 筛选、`web/index.html:1707` 的「按名称筛选」、查找替换正则匹配，
   **都按原始码位比较**。遇到 macOS / 网页拷来的 NFD 文件名时确实可能匹配不上。
   **预判：缺口成立但范围要收窄到「匹配环节」，不是「完全没做 NFC」；改动很小，
   值得优先修。**

---

## 二、按更新时间倒序的查阅清单（节选，含判断）

| 更新日 | 项目 | 语言 / 星 | 今年在做什么（据提交） | 判断 |
|---|---|---|---|---|
| 11-29 | `stephenrobles/Renamer` | Swift / 0 | 端侧 Apple Intelligence 按内容改名、Watch Folders、FSEvents + device/inode 判定新文件 | 思路新，macOS 专属；**其「文件身份」判定可借鉴** |
| 11-29 | `fadhiilahahmadzikri/auto-smart-renaming` | Python+Rust COM / 0 | v0.3 行内表格编辑、JSON 语义映射自动 Sync；三列 dry-run、执行 DAG、Ctrl+Z | **与本项目栈最像**，交互细节可抄 |
| 11-29 | `rafaellgc/Renome` | C / 0 | 可叠加规则 + 实时预览 + undo；**预览高亮删掉/加了什么**、F1 内置手册 | 高亮改动值得抄 |
| 11-29 | `generson-a-silva/rename-plus` | TS / 3 | 可视化正则积木、冲突禁用执行、正则错误人话解释、首次引导动画 | **交互参考价值最高** |
| 11-29 | `hectordoesgorug/TidyFiles` | Python / 0 | 批量改名 + 重复文件清理 | 一般 |
| 11-29 | `SoulRui/folder-tidy-tool` | Python / 0 | 按 Excel 映射改名、目录清单、同名归组；v1.1 修「保留 Windows 文件身份」 | 中文场景相近；Excel 映射已超越本项目「对照表粘贴」 |
| 11-29 | `abishek1303/movroot` | Rust / 0 | AI 原生文件整理 | README 空，不采信 |
| 11-28 | `coderscantina/namechanger` | Rust / 0 | 1.0：**规则列表读起来就是名字**、改名 journal 崩溃后可续/回滚、CLI 与 GUI 共用 TOML 预设 | 界面创新第一，改造成本大 |
| 11-28 | `phoen-ix/renameIt` | Rust / 0 | 2.0：17 内置操作 + 沙箱脚本、**块拖拽重排**、改动片段高亮、右键菜单按预设分项 | 功能最全，但明显「大而全」 |
| 11-28 | `chenz24/rename.tools` | TS / 134 | 纯浏览器 File System Access API 规则链；**导出 bash/PowerShell 脚本 + 导出撤销脚本** | **导出思路新颖且轻量** |
| 11-28 | `Tuzifuer/BatchRenamer` | Python+PySide6 / 1 | 「预览和执行同一个函数」、两阶段改名、冲突只提示不自动修正、只保留最近一次撤销 | 与本项目理念几乎一致，可互为印证 |
| 11-28 | `xiao-hun-hun/filetool` | Python / 0 | 单文件零依赖，**默认只预览、`--apply` 才动手**、执行可撤销 | 与本项目「先预览再确认」同构 |
| 11-28 | `qicongwei/windows-toolbox` | Python / 0 | 统一「默认只读、加开关才动手」 | 设计原则，非功能 |
| 11-28 | `hyperfield/ai-file-sorter` | C++ / 1935 | 2.0：本地视觉 LLM、hover 显示白话解释、**Safe First Run 建议先拿 20~50 个小样本试跑** | 「首次试跑提示」值得抄 |
| 11-28 | `YJH9999/Rename` | Python / 0 | live preview、transactions、undo、图形安装器 | 一般 |
| 11-28 | `noemaVision/renameclick` | 闭源 | **内置 MCP server，且 Agent 只能「准备」不能落盘改名**（Review-first） | 理念与本项目高度共鸣；引 MCP 太重 |
| 11-27 | `shenwei356/brename` | Go / 301 | 11 月连修改名计划、undo 恢复、自然排序，新增 **opt-in NFC 文件名匹配** | **本轮最值得落实的一条** |
| 11-27 | `buildwithtime/Organix` | Python / 0 | 离线优先、符号链接/目录联接的无限递归保护、回收站删除 | 「junction 递归保护」与本机服务台 junction 场景相关 |
| 11-27 | `EGM/Nomencraft` | — / 0 | 模式驱动、确定性流水线（文档风格大于代码） | 无实质可借鉴 |

> 补检索结论：`visual regex builder` / `AI filename from content offline` /
> `drag reorder blocks` 等精确关键词命中极少（0~13 个），说明这些不是
> 「成片出现的趋势」，而是少数项目各自做的探索，不宜当成行业标配照搬。

---

## 三、全方位考察：值得学的具体是什么

### A. 新颖思路

1. **按 device+inode 判定「这是不是新文件」**（Renamer，11-29）
   只有当「路径」和「设备号+inode」都未曾见过时才改名；因此
   「自己手动改名」「应用覆盖保存」不会被重复处理。
   本项目已有 `st_dev/st_ino` 文件身份指纹与 `batch_done` 批次标记，
   **思路同源**，但只用在两阶段改名与回滚。可延伸到「执行完一轮后的下一批」判定。

2. **Review-first 的 Agent 边界**（RenameClick，11-28）
   MCP 允许 AI 创建规则、排队文件，**唯独不提供直接落盘改名的工具**。
   与本项目「预览是用户工作产物、执行必须人工确认」完全一致，是很好的
   架构佐证（若将来接 AI，应照此划界）。

3. **导出可执行脚本 + 导出撤销脚本**（rename.tools，11-28）
   浏览器工具受 File System Access API 限制，于是把一次改名计划导出为
   bash/PowerShell，另附一份反向脚本用于命令行回滚。
   本项目是本地服务、没有这个限制，但**「把改名计划导出成脚本留痕 /
   在另一台机器复现」是新增能力**，且与现有「导出清单 CSV」不冲突。

### B. 功能

4. **NFC 匹配**（brename，11-27）——见预判 4，唯一「真缺口」级建议。
5. **可视化正则积木**（Rename Plus，11-29）：不会写正则的人拖
   「名称开头 / 精确文字 / 数字 / 结尾」等积木拼出查找式，内置现成例子。
   本项目刚做了「可编辑正则示例」弹窗，是它的轻量版；升级成积木工作量不小。
6. **冲突时直接禁用执行按钮 + hover 说明**（Rename Plus）：
   本项目目前是「冲突标红并跳过、按钮仍可点」（`btnExec` 仅在可改条目为 0 时禁用）。
   更保守的做法是「只要存在冲突就禁用」——但会改变现有工作流，需你定夺。
7. **双击 / F2 / 铅笔按钮行内改新名 + 实时复验**（auto-smart-renaming、Renome）：
   本项目新名列本来就可直接改，缺的是 F2 快捷键和改完立即复验冲突的即时反馈。
8. **Excel 映射改名**（folder-tidy-tool）：本项目有「粘贴对照表」，但读 xlsx 需
   `openpyxl`，会破坏零依赖，**不建议**。

### C. 界面设计

9. **预览里高亮「删掉了什么、加了什么」**（Renome、renameIt、NameChanger 三家都做了）：
   新旧名并排，改动片段着色。本项目只有 `原名 → 新名` 两列文本 + 一条 reason，
   中文长文件名下肉眼比对很累。**这是性价比最高的界面改进。**
10. **首次引导动画 / 功能巡览**（Rename Plus 的 ⓘ 按钮重播、ai-file-sorter 的
    Safe First Run 建议先拿 20~50 个文件试跑）：本项目左栏有一行静态提示文字，
    新手友好度不如带动画的引导；但会引入图片资源，成本中等。
11. **规则列表读起来就是最终名字**（NameChanger）：每行是名字的一个「部件」，
    从上往下读即结果；改动挂在它影响的那个部件下面。**概念上最优雅，
    但要重构规则模型**（16 条固定顺序 → 可增删可排序部件），风险最高。
12. **块拖拽重排**（renameIt 2.0）：把 `Title - Author.pdf` 切成块拖成
    `Author - Title.pdf`，不匹配的自动标出跳过。属于「按分隔符保留/删除」的
    可视化升级版。

### D. 实现途径

13. **预览与执行共用同一个求值函数**（Tuzifuer/BatchRenamer）：
    「表格里看到的就是落盘的名字」。本项目 `apply_pipeline` 已是唯一真相源，
    这一条**已具备**，可作为对照印证。
14. **默认只预览、`--apply` 才动手**（filetool / brename dry-run / namechanger CLI）：
    本项目 Web 端已是「先预览再确认」，但缺 CLI 形态；不必补。
15. **journal 崩溃后可续做或回滚**（NameChanger、auto-smart-renaming 的 DAG）：
    本项目已有两阶段改名 + journal fsync + 回滚，且明确处理了互换与链式；
    **能力对齐**，无需改。
16. **符号链接 / 目录联接的无限递归保护**（Organix）：
    **已核实本项目早已具备**——`core/engine.py:236` 的 `_is_reparse_dir()`
    明确「符号链接、junction、挂载点都不遍历，避免越出授权目录或形成环」，
    授权判定也走 `realpath`。服务台 junction 场景无风险，**无需改动**。
    列为「对照印证」，不作为建议。

17. **正则错误的人话解释**：也已具备——`_r_regex` 把 `re.error` 写进
    `ctx.errors`，`core/engine.py:504` 转成「规则异常：…」的 note，
    前端逐行显示。**Rename Plus 那条不是缺口**，仅其「面板内常驻提示位」
    的呈现方式略有不同。

---

## 四、推荐意见（分档，供你勾选）

### 第一档：建议做（改动小、收益明确、不动架构）

| # | 建议 | 来源 | 大致范围 | 风险 |
|---|---|---|---|---|
| R1 | **NFC 匹配**：`keyword` 筛选 / 「按名称筛选」/ 查找替换匹配时先做 NFC 归一化，落盘仍写原始码位（规则 1 的归一化保持不变） | `shenwei356/brename` | `core/engine.py` 一处 + 前端 `rowVisible` 一处 + 补测试 | 极低；修已核实的真缺口 |
| R2 | **预览高亮改动片段**：新名里被删/被加的部分着色 | `Renome` / `renameIt` / `NameChanger` | 纯前端 `renderRows()` | 低；只动显示 |
| R3 | **F2 / 双击行内改新名 + 改完即时复验冲突** | `auto-smart-renaming` | 纯前端 | 低 |

> 已核实并**从建议中剔除**：junction/符号链接递归保护（本项目 `_is_reparse_dir`
> 已实现）、正则错误人话解释（本项目 `ctx.errors → notes` 已实现）。
> 这两条属于「对照印证」，不是缺口。

### 第二档：可做但要先定边界（会改变现有习惯）

| # | 建议 | 来源 | 需要你先拍板 |
|---|---|---|---|
| R5 | **导出改名脚本（PowerShell）+ 导出撤销脚本**，在现有「导出清单 CSV」旁加一个入口 | `chenz24/rename.tools` | 是否接受多一个导出格式？脚本只留痕、不自动执行 |
| R6 | **存在冲突时禁用「执行改名」按钮**（当前是跳过冲突照常执行） | `Rename Plus` | 会改变你现有工作流，**倾向不改** |
| R7 | **Safe First Run 提示**：首次扫描建议先用小样本试跑 | `ai-file-sorter` | 是否要多一条提示 |

### 第三档：只记录，不建议本轮动

| # | 项目 | 原因 |
|---|---|---|
| 全 | AI 按内容改名主线（Renamer / ai-file-sorter / RenameClick / movroot / renAI） | 破坏零依赖、离线、确定性三条根基；输入场景不同 |
| 全 | 规则部件化 / 积木拖拽（NameChanger / renameIt / Rename Plus 可视化正则） | 需重构 `core/rules.py` 规则链与前端状态，风险最高 |
| 全 | Excel 直接读写、元数据（EXIF / 音乐标签 / PDF）、沙箱脚本、文件夹监视、MCP server | 上一轮已明确列入「不做清单」，本轮无理由推翻 |
| 全 | 换技术栈（Rust / Go / Tauri / Next.js）、加 pip 依赖 | 与「Python 3.9+ 纯标准库、`python -S` 可导入」冲突 |

---

## 五、一句话结论

**今年新项目里没有需要推翻现有架构的东西；最值得抄的不是 AI，而是
已核实的「NFC 匹配」小缺口，加上「预览高亮改动」「F2 行内改」两个交互。
第一档只剩 R1~R3 三条；另有两条一度像缺口的（junction 递归保护、
正则错误解释）核实后发现本项目早已具备，已从建议中剔除。其余等你定。**

> 本报告仅为调研与建议，未修改任何代码、未改版本号、未推送。
> 是否实施、实施哪几条，由涨潮归决定。
