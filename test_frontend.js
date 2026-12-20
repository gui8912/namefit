// 前端纯逻辑回归：Node 内置 assert/vm，无 npm 依赖。
'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const html = fs.readFileSync(path.join(__dirname, 'web', 'index.html'), 'utf8');
const match = html.match(/<script>([\s\S]*?)<\/script>/);
assert(match, '找不到前端 script');
// modified: 自然排序选项必须在，且与「按名称」并列可选
assert(html.includes('value="name_nat"'), '排序下拉要有「按名称（自然序）」');

// 30 行迷你 DOM：够运行筛选/加载方案这些会被真实界面触发的分支。
const elements = {};
function fakeEl(id) {
  return elements[id] || (elements[id] = {
    id, value: '', checked: false, textContent: '', innerHTML: '',
    style: {}, dataset: {},
    classList: {add() {}, remove() {}, toggle() {}},
    addEventListener() {},
    querySelectorAll() { return []; },
    querySelector() { return null; },  // modified: 授权列表行内编辑要用
    appendChild() {},
    insertAdjacentElement() {},
    remove() {},  // modified: 「仅看已选」空态占位节点会被移除
    setAttribute() {},  // modified: 按钮 aria-pressed
    focus() {}, select() {},
    click() {},  // modified: downloadText 里 a.click() 触发下载
  });
}
// modified: 规则状态持久化需要 localStorage / document.cookie 的桩。
const storage = {};
const cookieJar = {};
const blobs = [];  // modified: downloadText 产出的文本
const context = {
  console,
  localStorage: {
    getItem(k) { return Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null; },
    setItem(k, v) { storage[k] = String(v); },
    removeItem(k) { delete storage[k]; },
    _clear() { for(const k of Object.keys(storage)) delete storage[k]; },
  },
  document: {
    addEventListener() {},
    getElementById: fakeEl,
    querySelectorAll() { return []; },
    createElement() { return fakeEl('__new_' + Math.random()); },
    createDocumentFragment() { return fakeEl('__frag'); },
    body: {appendChild() {}, removeChild() {}},  // modified: 下载时临时挂 a 标签
    get cookie() { return Object.keys(cookieJar).map(k => k + '=' + cookieJar[k]).join('; '); },
    set cookie(v) {
      const pair = String(v).split(';')[0];
      const i = pair.indexOf('=');
      if(i > 0) cookieJar[pair.slice(0, i).trim()] = pair.slice(i + 1);
    },
    _clearCookies() { for(const k of Object.keys(cookieJar)) delete cookieJar[k]; },
  },
  window: {},
  URLSearchParams,
  confirm: () => true,   // modified: 模板覆盖/删除确认
  setTimeout,
  clearTimeout,
  fetch: async () => { throw new Error('测试中不应发起网络请求'); },
  // modified: 接住下载内容，用来断言 BOM 与行尾；URL 桩避免真的创建 blob 地址
  Blob: class { constructor(parts) { blobs.push(parts.join('')); } },
  URL: { createObjectURL() { return 'blob:test'; }, revokeObjectURL() {} },
};
vm.createContext(context);
vm.runInContext(match[1], context, {filename: 'index.html'});
const run = code => vm.runInContext(code, context);

assert.strictEqual(run("nameError('正常.txt')"), '');
assert(run("nameError('CON.txt')").includes('保留名'));
assert(run("nameError('COM¹.txt')").includes('保留名'));
assert(run("nameError('报告.')").includes('结尾'));
assert(run("nameError(' 开头空格.txt')").includes('开头'));
assert(run("nameError('a:b.txt')").includes('非法字符'));
assert(run("nameError('😀'.repeat(128))").includes('过长'));

assert.deepStrictEqual(Array.from(run("splitPair('\\\"a,b.txt\\\",\\\"b\\\"\\\"c.txt\\\"')")),
                       ['a,b.txt', 'b"c.txt']);
assert.strictEqual(run("withExt('b.doc', '.docx')"), 'b.docx');
assert.strictEqual(run("withExt('b', '.docx')"), 'b.docx');
assert.strictEqual(run("withExt('2026.10.29 会议', '.docx')"), '2026.10.29 会议.docx');
assert.strictEqual(run("withExt('报告 v1.2', '.docx')"), '报告 v1.2.docx');
assert.strictEqual(run("withExt('报告.pdf', '.docx')"), '报告.docx');
assert.strictEqual(run("parsePaths('D:\\\\dir\\\\a;b.txt')[0]"), 'D:\\dir\\a;b.txt');
assert.strictEqual(run("csvCell(' =SUM(A1:A2)')"), '"\' =SUM(A1:A2)"');
assert.strictEqual(run("csvCell('a\"b')"), '"a""b"');

// modified: 下载统一行尾 —— 已拼好的 CRLF 不能再被替换成 CR CR LF（脚本曾出过双 CR）
run("downloadText('t.ps1', 'a\\r\\nb\\nc')");
{
  const body = blobs[0];
  assert(body.startsWith('\ufeff'), '下载内容要带 BOM');
  assert(!body.includes('\r\r\n'), '不能出现双 CR');
  assert.strictEqual((body.match(/\r\n/g) || []).length, 2, '两处换行都应是 CRLF');
  assert.strictEqual((body.match(/(^|[^\r])\n/g) || []).length, 0, '不能残留裸 LF');
}

// 执行范围：所有 status=ok 且勾选的条目都参与，不再被 800 行静默截断。
run(`S.rows = Array.from({length: 901}, (_, i) => ({
  id: String(i), path: 'p' + i, old_name: 'a' + i, new_name: 'b' + i,
  status: 'ok', selected: true, dir: 'D:'
})); S.rows[0].status = 'conflict';`);
assert.strictEqual(run('executableRows().length'), 900);

// 筛选后全选只能选中可见行。
run(`S.rows = [
 {id:'1', path:'1', old_name:'报告A.txt', new_name:'A.txt', status:'ok', selected:false},
 {id:'2', path:'2', old_name:'报告B.txt', new_name:'B.txt', status:'ok', selected:false},
 {id:'3', path:'3', old_name:'其他.txt', new_name:'C.txt', status:'ok', selected:false}
]; refreshRenderedRows=()=>{}; updateStatFromRows=()=>{};`);
fakeEl('kw').value = '报告';
run('checkAll(true)');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'true,true,false');
fakeEl('kw').value = '';

// modified: 「仅看已选」只过滤显示 —— shownRow 同时受名称筛选与勾选约束；
// 全选/反选/执行范围仍按 rowVisible 算，不会因为开了过滤就失效或缩水。
run(`S.rows = [
 {id:'1', path:'1', old_name:'报告A.txt', new_name:'A.txt', status:'ok', selected:true},
 {id:'2', path:'2', old_name:'报告B.txt', new_name:'B.txt', status:'ok', selected:false},
 {id:'3', path:'3', old_name:'其他.txt', new_name:'C.txt', status:'ok', selected:true}
]; refreshRenderedRows=()=>{}; updateStatFromRows=()=>{};`);
run('setOnlySel(true, true)');
assert.strictEqual(run("S.rows.filter(shownRow).map(r=>r.id).join(',')"), '1,3');
assert.strictEqual(run("S.rows.filter(rowVisible).length"), 3, '名称筛选不受仅看已选影响');
assert.strictEqual(run("executableRows().length"), 2, '执行范围仍是已勾选的可改行');
run('checkAll(false)');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'false,false,false');
run('checkAll(true)');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'true,true,true',
  '开着仅看已选时全选仍能勾上被过滤隐藏的行');
run('invertSelection()');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'false,false,false');
fakeEl('kw').value = '报告';
run('checkAll(true)');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'true,true,false');
run('setOnlySel(false, true)');
assert.strictEqual(run("S.rows.filter(shownRow).length"), 2, '关掉后恢复显示名称筛选命中的行');
assert.strictEqual(run("S.onlySel"), false);
fakeEl('kw').value = '';

// modified: 「仅看冲突」只显示 status=conflict 的行，且与「仅看已选」互斥；
// 同样只过滤显示，全选/执行范围不变。
run(`S.rows = [
 {id:'1', path:'1', old_name:'a.txt', new_name:'A.txt', status:'ok', selected:true},
 {id:'2', path:'2', old_name:'b.txt', new_name:'X.txt', status:'conflict', selected:false},
 {id:'3', path:'3', old_name:'c.txt', new_name:'x.txt', status:'conflict', selected:false},
 {id:'4', path:'4', old_name:'d.txt', new_name:'d.txt', status:'unchanged', selected:false}
]; refreshRenderedRows=()=>{}; updateStatFromRows=()=>{};`);
run('setOnlySel(true, true)');
run('setOnlyConflict(true, true)');
assert.strictEqual(run("S.rows.filter(shownRow).map(r=>r.id).join(',')"), '2,3');
assert.strictEqual(run("S.onlySel"), false, '开仅看冲突会关掉仅看已选');
assert.strictEqual(run("S.onlyConflict"), true);
assert.strictEqual(run("executableRows().length"), 1, '冲突视图不影响执行范围');
run('checkAll(false)');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'false,false,false,false');
run('checkAll(true)');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'true,false,false,false',
  '开着仅看冲突时全选仍只勾可改行，不会被过滤卡住');
run('setOnlySel(true, true)');
assert.strictEqual(run("S.onlyConflict"), false, '开仅看已选会关掉仅看冲突');
assert.strictEqual(run("S.rows.filter(shownRow).map(r=>r.id).join(',')"), '1');
run('setOnlyConflict(true, true)');
run('setOnlyConflict(false, true)');
assert.strictEqual(run("S.rows.filter(shownRow).length"), 4, '关掉后恢复全部');

// 方案 enabled:{} 必须保持“全关”，不能被默认值重新打开。
run(`S.state = {default_enabled:{a:true,b:true}, default_params:{},
  rules:[{id:'a'},{id:'b'}]};
S.presets = [{name:'全关', enabled:{}, params:{}}];
S.enabled = {a:true,b:true};
renderRules=()=>{}; schedulePreview=()=>{}; toast=()=>{};`);
fakeEl('presetSel').value = '全关';
run('loadPreset()');
assert.strictEqual(run('S.enabled.a'), false);
assert.strictEqual(run('S.enabled.b'), false);

// 手工编辑校验：修回原名必须 unchanged 且不勾选；同批重名必须 conflict。
run(`S.rows = [
 {id:'1', old_name:'a.txt', new_name:'a.txt', ext:'.txt', dir:'D:', status:'ok', selected:true},
 {id:'2', old_name:'b.txt', new_name:'x.txt', ext:'.txt', dir:'D:', status:'ok', selected:true}
]; revalidateRows(new Set());`);
assert.strictEqual(run("S.rows[0].status"), 'unchanged');
assert.strictEqual(run("S.rows[0].selected"), false);
run(`S.rows[1].new_name='a.txt'; revalidateRows(new Set([S.rows[1]]));`);
assert.strictEqual(run("S.rows[1].status"), 'conflict');
run(`S.rows[0].new_name='c.txt'; S.rows[1].new_name='c.txt'; revalidateRows(new Set());`);
assert.strictEqual(run("S.rows.every(r => r.status === 'conflict')"), true);

// ===== 2026-11-05 审计回归：以下整段为新增，整体视为 // modified =====
// modified: nameError 必须与后端 validate.RESERVED_NAMES 对齐（原来漏 CLOCK$/COM0/LPT0）。
assert(run("nameError('CLOCK$.txt')").includes('保留名'));
assert(run("nameError('COM0.txt')").includes('保留名'));
assert(run("nameError('LPT0.txt')").includes('保留名'));
assert(run("nameError('CONIN$.txt')").includes('保留名'));
assert(run("nameError('a\\uD800b.txt')").includes('孤立代理项'));
assert(run("nameError('\\uDC00x.txt')").includes('孤立代理项'));
assert.strictEqual(run("nameError('😀正常.txt')"), '');  // 合法代理对不能被误判
assert(run("nameError('😀'.repeat(128))").includes('过长'));

// modified: 服务端标记的其他冲突（父子目录同批）不能在任意手工编辑后被重置为"可改"。
run(`S.rows = [
 {id:'1', path:'p1', old_name:'目录', new_name:'目录X', ext:'', dir:'D:',
  status:'conflict', selected:false, _previewName:'目录X',
  _previewStatus:'conflict',
  _previewReason:'该目录内部还有同批条目，请先改内部或分两批处理'},
 {id:'2', path:'p2', old_name:'a.txt', new_name:'b.txt', ext:'.txt',
  dir:'D:', status:'ok', selected:true}
]; revalidateRows(new Set([S.rows[1]]));`);
assert.strictEqual(run("S.rows[0].status"), 'conflict');
assert.strictEqual(run("S.rows[0].selected"), false);
assert.strictEqual(run("S.rows[1]._manual"), true);  // 手工名被标记

// modified: csvCell 给"前导空格 + 公式"加的防护符，重导入时要能还原。
const csvLine = '"' + "' =SUM(A1)" + '","b.txt"';
assert.deepStrictEqual(Array.from(run('splitPair(' + JSON.stringify(csvLine) + ')')),
                       ['=SUM(A1)', 'b.txt']);

// modified: 名字本身就以 '= 开头时，必须用双层防护，重导入要原样退回。
const oddName = "'=报告.txt";
const oddCell = run('csvCell(' + JSON.stringify(oddName) + ')');
assert.deepStrictEqual(
  Array.from(run('splitPair(' + JSON.stringify(oddCell + ',"新名.txt"') + ')')),
  [oddName, '新名.txt']);

// modified: 全选要说明「哪些行没勾上、为什么」，不能静默无反应。
run('let _toastMsg = ""; toast = (m) => { _toastMsg = m; };');
fakeEl('kw').value = '';
run(`S.rows = [
 {id:'1', path:'p1', old_name:'A.txt', new_name:'A.txt', status:'unchanged', selected:false, dir:'D:'},
 {id:'2', path:'p2', old_name:'B.txt', new_name:'C.txt', status:'ok', selected:false, dir:'D:'},
 {id:'3', path:'p3', old_name:'D.txt', new_name:'E.txt', status:'conflict', selected:false, dir:'D:'}
]; refreshRenderedRows=()=>{}; updateStatFromRows=()=>{};`);
run('checkAll(true)');
assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'false,true,false');
assert(run('_toastMsg').includes('2 条因'), '未说明不可改的行数');
fakeEl('kw').value = 'A';
run('checkAll(true)');
assert(run('_toastMsg').includes('被名称筛选隐藏'), '未说明被搜索框隐藏的行');
fakeEl('kw').value = '';

// modified: 勾选继承——「未变化」行的 false 是默认值，不是用户取消；规则改了要回到默认勾选。
assert.strictEqual(run("inheritSelected({status:'unchanged',selected:false},{status:'ok',selected:true})"), true,
                   '未变化行变可改后应默认勾选');
assert.strictEqual(run("inheritSelected({status:'ok',selected:false},{status:'ok',selected:true})"), false,
                   '用户主动取消的勾选要保留');
assert.strictEqual(run("inheritSelected(undefined,{status:'ok',selected:true})"), true,
                   '首次预览按服务端默认');
assert.strictEqual(run("inheritSelected({status:'ok',selected:true},{status:'conflict',selected:false})"), false,
                   '变成冲突就不能勾');

// modified: 重新预览必须保留手工名：原来只继承 selected，改一下排序/规则就静默丢掉。
context.fetch = async () => ({ok: true, json: async () => ({
  ok: true, sid: 's1', stat: {},
  rows: [{id:'9', path:'p1', dir:'D:', old_name:'a.txt',
          new_name:'规则算出的.txt', ext:'.txt', is_dir:false, size:1,
          mtime:0, status:'ok', reason:'', selected:true, applied:[], notes:[]}]
})});

// modified: 目录框返回正斜杠时，已被父目录授权的中文子目录不能误判成「未授权」。
const call = (fn, ...args) =>
  run(fn + '(' + args.map(a => JSON.stringify(a)).join(',') + ')');
assert.strictEqual(
  call('normPath', 'D:/m3u8dl/new02/新版医疗器械GMP文件训练营'),
  call('normPath', 'D:\\m3u8dl\\new02\\新版医疗器械GMP文件训练营'));
assert.strictEqual(
  call('isCoveredByRoots', 'D:/m3u8dl/new02/新版医疗器械GMP文件训练营', ['D:\\m3u8dl']),
  true);
assert.strictEqual(
  call('isCoveredByRoots', 'D:/m3u8dl备份/x', ['D:\\m3u8dl']),
  false, '目录边界必须比对到分隔符，不能把 D:\\m3u8dl备份 当成子目录');

(async () => {
  run(`S.root='D:'; S.sid='s1'; S.rows=[{id:'1', path:'p1', dir:'D:',
    old_name:'a.txt', new_name:'手改.txt', ext:'.txt', status:'ok',
    selected:true, _manual:true}];
    renderRows=()=>{}; updateStatFromRows=()=>{};`);
  await run('preview()');
  assert.strictEqual(run("S.rows[0].new_name"), '手改.txt');
  assert.strictEqual(run("S.rows[0]._manual"), true);
  assert.strictEqual(run("S.rows[0].status"), 'ok');
  run('preview = () => {}; resetManualNames();');  // 一键恢复规则计算
  assert.strictEqual(run("S.rows.some(r => r._manual)"), false);

  // modified: 筛选残留把文件全排掉时，0 项必须明确点出筛选框，不能静默显示空列表。
  context.fetch = async () => ({ok: true, json: async () => ({
    ok: true, root: 'D:', sid: 's2', count: 0, truncated: false, items: []
  })});
  run('S.scanSeq=0; S.previewSeq=0; toast = (m) => { _toastMsg = m; };');
  fakeEl('path').value = 'D:';
  fakeEl('excludePat').value = '*.mp4';
  await run('scan(false)');
  assert(run('_toastMsg').includes('只包含 / 排除'), '0 项时未提示筛选残留');
  fakeEl('excludePat').value = '';
  await run('scan(false)');
  assert(run('_toastMsg').includes('目录是空的'), '0 项时未区分空目录');

  // modified: 「原文件名」列头排序，与工具栏下拉框 / 升降序按钮保持联动。
  fakeEl('sortBy').value = 'size';
  run('S.sortDesc = true; syncSortUI();');
  assert.strictEqual(fakeEl('thOldMark').textContent, '↕', '非名称排序时列头不应显示升降序');
  run('sortByOldName()');
  assert.strictEqual(fakeEl('sortBy').value, 'name', '点列头应切到按名称排序');
  assert.strictEqual(run('S.sortDesc'), false, '从其它排序切过来应先给升序');
  assert.strictEqual(fakeEl('thOldMark').textContent, '↑');
  assert.strictEqual(fakeEl('sortDir').textContent, '↑');
  run('sortByOldName()');
  assert.strictEqual(run('S.sortDesc'), true, '再点一次应切换为降序');
  assert.strictEqual(fakeEl('thOldMark').textContent, '↓');

  // modified: 反选只翻转「可见 + 可改」的行；不可改的行保持未勾。
  fakeEl('kw').value = '';
  run(`S.rows = [
    {id:'1', path:'p1', old_name:'A.txt', new_name:'B.txt', status:'ok', selected:true, dir:'D:'},
    {id:'2', path:'p2', old_name:'C.txt', new_name:'D.txt', status:'ok', selected:false, dir:'D:'},
    {id:'3', path:'p3', old_name:'E.txt', new_name:'F.txt', status:'conflict', selected:true, dir:'D:'}
  ];`);
  run('invertSelection()');
  assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'false,true,false');
  assert(run('_toastMsg').includes('反选后勾选 1 条'), '反选要有明确反馈');

  // modified: 名称筛选隐藏的行不能进入执行范围，反选也要把它的勾选清掉。
  fakeEl('kw').value = 'A';
  run(`S.rows = [
    {id:'1', path:'p1', old_name:'A.txt', new_name:'B.txt', status:'ok', selected:true, dir:'D:'},
    {id:'2', path:'p2', old_name:'Z.txt', new_name:'Y.txt', status:'ok', selected:true, dir:'D:'}
  ];`);
  assert.strictEqual(run('executableRows().length'), 1, '隐藏行不能被执行');
  run('invertSelection()');
  assert.strictEqual(run("S.rows.map(r=>r.selected).join(',')"), 'false,false');
  assert(run('_toastMsg').includes('已取消勾选'), '需说明隐藏行被取消勾选');
  fakeEl('kw').value = '';

  // modified: 浏览选目录由服务端一步完成授权 + 扫描，前端只同步会话并预览。
  context.fetch = async () => ({ok: true, json: async () => ({
    ok: true, path: 'D:/m3u8dl/new02/新版医疗器械GMP文件训练营',
    root: 'D:\\m3u8dl\\new02\\新版医疗器械GMP文件训练营',
    sid: 's-bridge', count: 23, trusted_roots: ['D:\\m3u8dl'], auth_only: false
  })});
  await run('pickFolder(false)');
  assert.strictEqual(run('S.sid'), 's-bridge');
  assert(run('S.root').includes('新版医疗器械GMP文件训练营'));
  assert(run('_toastMsg').includes('已加入 23 项'), '应报告加入条数');

  // modified: 无存档时（首次使用 / 清空浏览器数据）全关。
  // modified: 后端 default_enabled 里 7 条是 ON，UI 不能照抄。
  const stateRules = ['t2s','fullwidth','cn_num','noise','clean','date_front','trim','regex'];
  context.fetch = async () => ({ok: true, json: async () => ({
    ok: true,
    default_enabled: {t2s:true, fullwidth:true, cn_num:true, noise:true,
                      clean:true, date_front:true, trim:true, regex:false},
    default_params: {},
    rules: stateRules.map(id => ({id})),
    trusted_roots: [], lower_ext: false
  })});
  context.localStorage._clear();
  context.document._clearCookies();
  run('S.enabled = {t2s:true, cn_num:true}; renderRules=()=>{}; schedulePreview=()=>{}; toast=()=>{};');
  await run('boot()');
  assert.strictEqual(run('Object.keys(S.enabled).length'), stateRules.length,
                     '每条规则都要有明确的 false，不能留缺失键');
  assert(run('Object.values(S.enabled).every(v => v === false)'),
         '无存档时从全关开始');
  assert.strictEqual(run('S.enabled.t2s'), false, '默认 ON 的繁转简也必须关掉');

  // modified: 无存档时扫描选项用新基线：含子目录 / 扩展名小写 / 冲突加序号默认勾，
  // modified: 包含文件夹默认不勾。必须显式写一遍，不能被浏览器自动恢复的旧表单值带偏。
  assert.strictEqual(fakeEl('recursive').checked, true, '含子目录默认打勾');
  assert.strictEqual(fakeEl('includeDirs').checked, false, '包含文件夹默认不勾');
  assert.strictEqual(fakeEl('autoDedupe').checked, true, '冲突自动加序号默认打勾');
  assert.strictEqual(fakeEl('lowerExt').checked, true, '扩展名小写默认打勾');

  // modified: 记住上次勾选 —— 改两条规则 + 一个参数，写盘后模拟刷新恢复。
  run('clearTimeout(_uiSaveTimer); S.persistReady = true;');
  run(`S.enabled.cn_num = true; S.enabled.regex = true;
       S.params.cn_num = {ordinal_single: true}; writeUiState();`);
  assert(context.localStorage.getItem('rename-ui-state-v1'), '应写入 localStorage');
  assert(context.document.cookie.includes('rename_rules='), 'cookie 也要写一份');
  run(`S.enabled = allOffEnabled();
       S.params = JSON.parse(JSON.stringify(S.state.default_params));
       S.persistReady = false;`);
  await run('boot()');
  assert.strictEqual(run('S.enabled.cn_num'), true, '刷新后要恢复上次勾选的中文数字');
  assert.strictEqual(run('S.enabled.regex'), true, '刷新后要恢复上次勾选的查找替换');
  assert.strictEqual(run('S.enabled.t2s'), false, '没勾的仍保持关闭');
  assert.strictEqual(run('S.params.cn_num.ordinal_single'), true, '规则参数也要一起记住');

  // modified: 扫描选项也要记忆 —— 关掉含子目录、勾上包含文件夹，写盘后模拟刷新。
  run(`clearTimeout(_uiSaveTimer);
       $('recursive').checked = false; $('includeDirs').checked = true;
       $('lowerExt').checked = false; $('autoDedupe').checked = false;
       writeUiState();`);
  assert(context.localStorage.getItem('rename-ui-state-v1').includes('"opts"'),
         'localStorage 要带上扫描选项');
  assert(context.document.cookie.includes('rename_opts='), '选项 cookie 也要写一份');
  run(`applyScanOpts(defaultScanOpts()); S.persistReady = false;`);
  await run('boot()');
  assert.strictEqual(fakeEl('recursive').checked, false, '刷新后要记住含子目录被关掉');
  assert.strictEqual(fakeEl('includeDirs').checked, true, '刷新后要记住包含文件夹被勾上');
  assert.strictEqual(fakeEl('lowerExt').checked, false, '刷新后要记住扩展名小写被关掉');
  assert.strictEqual(fakeEl('autoDedupe').checked, false, '刷新后要记住冲突加序号被关掉');

  // modified: 存档里的未知 rule id 不能混进界面（版本升级/降级）。
  const savedUi = JSON.parse(context.localStorage.getItem('rename-ui-state-v1'));
  savedUi.enabled.__obsolete_rule__ = true;
  context.localStorage.setItem('rename-ui-state-v1', JSON.stringify(savedUi));
  run('S.enabled = allOffEnabled(); S.persistReady = false;');
  await run('boot()');
  assert.strictEqual(run('S.enabled.__obsolete_rule__'), undefined, '未知规则 id 应被忽略');

  // modified: 服务台换端口时 localStorage 读不到，cookie 里的开关与选项都要兜底。
  context.localStorage._clear();
  run('S.enabled = allOffEnabled(); S.persistReady = false;');
  await run('boot()');
  assert.strictEqual(run('S.enabled.cn_num'), true, 'cookie 应跨端口兜底恢复开关');
  assert.strictEqual(fakeEl('recursive').checked, false, '选项也要跨端口兜底恢复');
  assert.strictEqual(fakeEl('includeDirs').checked, true, '选项也要跨端口兜底恢复');

  // modified: 两个存储都空时回到全关。
  context.document._clearCookies();
  run('S.enabled = allOffEnabled(); S.persistReady = false;');
  await run('boot()');
  assert(run('Object.values(S.enabled).every(v => v === false)'),
         '清空浏览器数据后从全关开始');

  // modified: 一键清理：库为空要引导去编辑，有词要开启「清理库删词」并重算。
  run(`renderRules=()=>{}; saveUiState=()=>{}; preview=async()=>{ _previewed=true; };
       toast=(m,k)=>{ _toastMsg=m; }; schedulePreview=()=>{};
       S.enabled.noise=false; S.root='D:'; _toastMsg=''; _previewed=false;`);
  context.fetch = async () => ({ok:true, json: async()=>({ok:true, words:[]})});
  await run('oneClickClean()');
  assert(run('_toastMsg').includes('清理库还是空的'), '空库应提示先加词');
  assert.strictEqual(run('S.enabled.noise'), false, '空库不该开启规则');

  context.fetch = async () => ({ok:true, json: async()=>({ok:true, words:['训练营','新版']})});
  await run('oneClickClean()');
  assert.strictEqual(run('S.enabled.noise'), true, '一键清理要开启清理库删词');
  assert.strictEqual(fakeEl('noiseToggle').checked, true, '拨动开关要跟着打开');
  assert.strictEqual(run('_previewed'), true, '有目录时应当立即重算');
  assert(run('_toastMsg').includes('已按清理库清掉 2 个词'), '要报告清了几个词');

  // modified: 按钮点一次触发一次，再点仍触发清理，不再负责关闭。
  run(`_previewed=false; _toastMsg='';`);
  await run('oneClickClean()');
  assert.strictEqual(run('S.enabled.noise'), true, '再点按钮不该关掉清理');
  assert.strictEqual(run('_previewed'), true, '再点应再触发一次重算');

  // modified: 关闭走「启用」拨动开关，按钮文字全程不变。
  run(`_toastMsg='';`);
  run('toggleNoise(false)');
  assert.strictEqual(run('S.enabled.noise'), false, '拨动开关关掉要禁用清理');
  assert.strictEqual(fakeEl('noiseToggle').checked, false, '开关状态要回显');
  assert(run('_toastMsg').includes('已关闭清理库删词'), '要提示已关闭');
  run('toggleNoise(true)');
  assert.strictEqual(run('S.enabled.noise'), true, '拨回去要重新启用');
  assert.strictEqual(fakeEl('noiseToggle').checked, true, '开关状态要回显');

  // modified: 查找替换历史 —— 最近 10 条、去重、最新在前；纯空格也要留（删空格用法）。
  context.localStorage.removeItem('rename-text-history-v1');
  run(`pushTextHistory('regex:pattern','副本'); pushTextHistory('regex:pattern','训练营');
       pushTextHistory('regex:pattern','副本'); pushTextHistory('regex:repl','');
       pushTextHistory('regex:pattern',' ');`);
  assert.deepStrictEqual(Array.from(run("getTextHistory('regex:pattern')")),
                         [' ', '副本', '训练营'], '去重后移到最前 + 保留纯空格');
  assert.strictEqual(run("getTextHistory('regex:repl').length"), 0, '空串不该记');
  assert.strictEqual(run("historyKey('regex','repl')"), 'regex:repl');
  assert.strictEqual(run("historyKey('cn_num','pattern')"), null, '其它规则不记历史');
  run(`for(let i=0;i<15;i++) pushTextHistory('regex:pattern','词'+i);`);
  assert.strictEqual(run("getTextHistory('regex:pattern').length"), 10, '最多 10 条');
  assert.strictEqual(run("getTextHistory('regex:pattern')[0]"), '词14', '第 11 条应挤掉最老的');
  assert(run("historyDatalist('regex:pattern')").includes('value="词14"'),
         'datalist 要带上历史项');
  context.localStorage.removeItem('rename-text-history-v1');

  // modified: 正则示例 —— 内置非空、可编辑存盘、恢复默认、「填入」写回规则参数。
  assert(run('DEFAULT_REGEX_EXAMPLES.length') >= 5, '内置示例要够用');
  assert(run("DEFAULT_REGEX_EXAMPLES.every(x => x.includes('=>'))"), '每条都要有 =>');
  context.localStorage.removeItem('rename-regex-examples-v1');
  assert.deepStrictEqual(Array.from(run('loadRegexExamples()')),
                         Array.from(run('DEFAULT_REGEX_EXAMPLES')), '无存档时用内置示例');
  fakeEl('regexExamplesText').value = '我的正则 => 我的替换\n\n  \\d+ => 数字  ';
  assert.strictEqual(run('regexExampleLines().length'), 2, '空行要忽略');
  assert.deepStrictEqual(Array.from(run('regexExampleLines()')),
                         ['我的正则 => 我的替换', '\\d+ => 数字'], '首尾空格要去掉');
  run('saveRegexExamples()');
  assert(run("loadRegexExamples()[0]"), '我的正则 => 我的替换', '保存后要读回');
  // 填入第 0 条：查找/替换写进 S.params.regex，并启用规则
  run('renderRules=()=>{}; saveUiState=()=>{}; schedulePreview=()=>{}; closeMask=()=>{}; toast=()=>{};');
  run(`S.params = {}; S.enabled.regex = false; useRegexExample(0);`);
  assert.strictEqual(run('S.params.regex.pattern'), '我的正则', '填入查找串');
  assert.strictEqual(run('S.params.regex.repl'), '我的替换', '填入替换串');
  assert.strictEqual(run('S.enabled.regex'), true, '填入后要启用规则');
  // 「留空」占位要还原成空替换串，不能把提示文字写进文件名
  fakeEl('regexExamplesText').value = 'aaaa => （留空）';
  run(`S.params = {}; useRegexExample(0);`);
  assert.strictEqual(run('S.params.regex.repl'), '', '留空占位应还原为空串');

  // modified: 每条示例带「（原名 → 新名）」对比；对比只展示，不写进规则参数
  assert(run("DEFAULT_REGEX_EXAMPLES.every(x => x.includes('→'))"),
         '内置示例要带前后对比');
  const demoParsed = run("parseRegexExample('(\\\\d+) => 数字$1（01.序言 → 01_序言）')");
  assert.strictEqual(demoParsed.pattern, '(\\d+)', '对比括号不能混进查找串');
  assert.strictEqual(demoParsed.repl, '数字$1', '对比括号不能混进替换串');
  assert.strictEqual(demoParsed.demo, '01.序言 → 01_序言', '要解析出对比文本');
  const spaceParsed = run("parseRegexExample('一个空格 => （替换为留空：删空格；第九章 第一部分 → 第九章第一部分）')");
  assert.strictEqual(spaceParsed.pattern, ' ', '「一个空格」占位要还原真空格');
  assert.strictEqual(spaceParsed.repl, '', '占位说明要还原成空替换');
  // modified: 公文示例的对比文字本身含全角括号，解析器不能把它切碎
  const govLine = "(〔\\d{4}〕\\d+号)（([^（）]+)）$ => $1$2（桂药监党〔2026〕8号（关于调整局领导分工的通知） → 桂药监党〔2026〕8号关于调整局领导分工的通知）";
  const govParsed = run('parseRegexExample(' + JSON.stringify(govLine) + ')');
  assert.strictEqual(govParsed.pattern, '(〔\\d{4}〕\\d+号)（([^（）]+)）$',
                     '模式里的全角括号要完整保留');
  assert.strictEqual(govParsed.repl, '$1$2', '替换串不能被对比文字污染');
  assert(govParsed.demo.includes('（关于调整局领导分工的通知）'),
         '对比文字里的全角括号要完整保留');
  assert(run('DEFAULT_REGEX_EXAMPLES.length') >= 11, '公文去括号示例要在内置列表里');
  // 列表要显示对比、且「填入」用的索引仍对得上
  fakeEl('regexExamplesText').value = 'aaaa => bb（甲 → 乙）\ncc => dd';
  run('renderRegexExampleList()');
  assert(fakeEl('regexExampleList').innerHTML.includes('甲 → 乙'), '列表要显示对比');
  assert(fakeEl('regexExampleList').innerHTML.includes('useRegexExample(0)'), '按钮索引要保留');
  run(`S.params = {}; useRegexExample(0);`);
  assert.strictEqual(run('S.params.regex.repl'), 'bb', '填入时不能把对比写进替换串');
  context.localStorage.removeItem('rename-regex-examples-v1');

  // modified: 空格 / 换行 / 逗号 / 顿号 / 分号都算分隔符，与后端一致。
  assert.strictEqual(run("wordsFromText('训练营 新版\\n第一部分,副本、临时;终稿').length"), 6);
  assert.strictEqual(run("wordsFromText('   ').length"), 0);

  // modified: R1 按名称筛选的 NFC 匹配 —— NFD 文件名要能被 NFC 关键词命中。
  fakeEl('kw').value = 'café';
  assert.strictEqual(run("rowVisible({old_name:'cafe\\u0301报告', new_name:'x'})"), true,
                     'NFD 文件名要能被 NFC 关键词筛到');
  fakeEl('kw').value = 'cafe\u0301';
  assert.strictEqual(run("rowVisible({old_name:'café报告', new_name:'x'})"), true,
                     'NFC 文件名也要能被 NFD 关键词筛到');
  fakeEl('kw').value = '不存在';
  assert.strictEqual(run("rowVisible({old_name:'café报告', new_name:'x'})"), false,
                     '不匹配的仍要隐藏');
  fakeEl('kw').value = '';

  // modified: R2 改动片段高亮 —— 删除红划线 / 新增绿底，只显示变化区。
  const dh = run("diffHtml('2026-03-15报告', '2026年03月15日报告')");
  assert(dh.includes('<del>'), '要标出被删片段');
  assert(dh.includes('<ins>'), '要标出被加片段');
  assert(run("noteHtml({old_name:'a副本',new_name:'a',reason:'x'})").includes('title="改动片段'),
         'diff 行要有说明 title');
  assert.strictEqual(run("diffHtml('同一名字', '同一名字')"), '', '无变化不显示 diff');
  assert.strictEqual(run("diffHtml('', '')"), '', '空名不显示 diff');
  // 长名字退化路径不能报错，且仍要给出差异
  assert(run("diffHtml('甲'.repeat(300), '乙'.repeat(300))").includes('<ins>'),
         '超长名字也要高亮，不能卡死');
  // noteHtml 有差异时优先显示 diff，无差异时回退到原因文本
  assert(run("noteHtml({old_name:'报告副本',new_name:'报告',reason:'移除噪声词'})").includes('<del>'),
         '有差异时显示 diff');
  assert(run("noteHtml({old_name:'报告',new_name:'报告',reason:'与原名相同'})").includes('与原名相同'),
         '无差异时显示原因');
  assert(run("noteHtml({old_name:'cafe\\u0301报告',new_name:'café报告',reason:'Unicode 归一化'})")
         .includes('Unicode 归一化'), '只有 NFC 编码差异时显示原因，不碎成 diff');

  // modified: R3 行内编辑 —— focusEdit 对禁用框返回 false，对可编辑框聚焦并全选。
  assert.strictEqual(run('focusEdit(null)'), false, '空输入框直接返回 false');
  const fakeInput = fakeEl('__edit_probe');
  fakeInput.disabled = false;
  fakeInput.select = () => { fakeInput._selected = true; };
  assert.strictEqual(run("focusEdit($('__edit_probe'))"), true, '可编辑框返回 true');
  assert.strictEqual(fakeInput._selected, true, '进入编辑要全选，方便直接打字覆盖');
  fakeInput.disabled = true;
  assert.strictEqual(run("focusEdit($('__edit_probe'))"), false, '禁用框不能编辑');
  // 手工改动后仍由 revalidateRows 即时复验（已有逻辑，确认没被 R2 破坏）
  run(`S.rows = [{id:'r1', old_name:'a.txt', new_name:'a.txt', dir:'D:', status:'ok', selected:true}];
       S.rows[0].new_name='b.txt'; revalidateRows(new Set([S.rows[0]]));`);
  assert.strictEqual(run('S.rows[0].status'), 'ok', '改成合法新名应可改');
  assert.strictEqual(run('S.rows[0]._manual'), true, '手工改动要打标记，不被规则重算覆盖');

  // modified: R5 PowerShell 脚本转义 —— 单引号串里的 ' 要翻倍，$ 与反引号保持字面
  assert.strictEqual(run("psStr(\"D:/a'b/c\")"), "'D:/a''b/c'", '单引号要翻倍');
  assert.strictEqual(run("psStr('$env:TEMP`x')"), "'$env:TEMP`x'", '$ 与反引号不转义');
  // exportScripts 只挑 status=ok 且真改名的条目；用桩接住两个下载文件
  run(`globalThis.downloadText = (name, text) => { globalThis._dl.push([name, text]); };
       globalThis._dl = [];`);
  run(`S.rows = [
    {id:'a', old_name:'旧.txt', new_name:'新.txt', dir:'D:/x', ext:'.txt', status:'ok', selected:true},
    {id:'b', old_name:'同.txt', new_name:'同.txt', dir:'D:/x', ext:'.txt', status:'ok', selected:true},
    {id:'c', old_name:'冲突.txt', new_name:'x.txt', dir:'D:/x', ext:'.txt', status:'conflict', selected:false}
  ]; toast=()=>{};`);
  // 撤销脚本延迟 300ms 触发，测试里用真实定时器等一下
  await run('exportScripts()');
  await new Promise(res => setTimeout(res, 400));
  const dl = context._dl;
  assert.strictEqual(dl.length, 2, '应导出改名 + 撤销两个脚本');
  assert(dl[0][1].includes('Rename-Item -LiteralPath'), '要用 LiteralPath 避免通配符误伤');
  assert(dl[0][1].includes('Split-Path -Leaf'), '临时名要用完整路径，取名时用 Split-Path');
  assert(dl[0][1].includes('$steps = @('), '脚本要自包含步骤表');
  assert(dl[0][1].includes('$ErrorActionPreference = "Stop"'), '出错要停下');
  assert(dl[0][1].includes('D:\\x\\旧.txt'), '改名脚本要含原路径');
  assert(!dl[0][1].includes('同.txt'), '无变化的条目不应导出');
  assert(dl[1][1].includes('D:\\x\\新.txt'), '撤销脚本从新名回到旧名');
  assert(dl[1][1].includes('D:\\x\\旧.txt'), '撤销脚本要含原路径');

  // modified: A1 导出主名 → 外部编辑器改 → 单列粘回，形成闭环
  run(`S.rows = [
    {id:'s1', old_name:'旧甲.txt', new_name:'新甲.txt', dir:'D:/x', ext:'.txt', status:'ok', selected:true},
    {id:'s2', old_name:'旧乙.pdf', new_name:'旧乙.pdf', dir:'D:/x', ext:'.pdf', status:'ok', selected:true}
  ]; toast=()=>{};`);
  assert.strictEqual(run('stemOf(S.rows[0])'), '新甲', '主名要去掉扩展名');
  assert.strictEqual(run('stemOf(S.rows[1])'), '旧乙', '未改名的也要取主名');
  // downloadText 已被上一个用例换成桩，这里同样从 _dl 取（BOM/CRLF 由 downloadText 自身负责）
  run('globalThis._dl = [];');
  run('exportStems()');
  const dlStems = context._dl;
  assert.strictEqual(dlStems.length, 1, '要下载一个文件');
  assert.deepStrictEqual(dlStems[0][1].split('\n'), ['新甲', '旧乙'],
                         '一行一个主名，顺序与勾选一致');
  // 单列粘回 + 按顺序对应：扩展名要沿用原来的
  run(`renderRows=()=>{}; updateStatFromRows=()=>{}; closeMask=()=>{}; revalidateRows=()=>{};`);
  fakeEl('impText').value = '改后甲\n改后乙';
  fakeEl('impByOrder').checked = true;
  run('applyImport()');
  assert.strictEqual(run('S.rows[0].new_name'), '改后甲.txt', '单列要补回原扩展名');
  assert.strictEqual(run('S.rows[1].new_name'), '改后乙.pdf', '单列要按顺序对应第二个');
  assert.strictEqual(run('S.rows[0].reason'), '来自对照表', '要标记来源');

  // modified: 筛选器（参照 Everything）：默认分类齐全、按类型填「只包含」。
  assert(run('DEFAULT_FILTERS.length') >= 8, '至少 8 个内置筛选器');
  assert.strictEqual(
    run("DEFAULT_FILTERS.some(f => f.name === '视频' && f.include.includes('*.mp4'))"), true);
  assert.strictEqual(
    run("DEFAULT_FILTERS.find(f => f.name === '文件夹').dirOnly"), true);
  assert.strictEqual(
    run("normalizeFilters([{name:'A'},{name:'A'},{name:''}]).filter(f=>f.name==='A').length"), 1,
    '同名筛选器只保留一个');
  assert.strictEqual(
    run("normalizeFilters([]).some(f => f.name === '所有')"), true,
    '始终保留「所有」');

  run(`_filters = normalizeFilters(DEFAULT_FILTERS); renderFilterSelect('');
       S.root=''; toast=(m,k)=>{ _toastMsg=m; }; _toastMsg='';`);
  fakeEl('filterSel').value = '视频';
  run('applyFilter()');
  assert(fakeEl('includePat').value.includes('*.mp4'), '选视频应把 mp4 写入只包含');
  assert(run('_toastMsg').includes('视频'), '未扫描时应提示已选择');
  run('filterChangedManually()');
  assert.strictEqual(fakeEl('filterSel').value, '', '手动改只包含后下拉应回到所有');
  fakeEl('filterSel').value = '文件夹';
  run('applyFilter()');
  assert.strictEqual(fakeEl('includePat').value, '', '文件夹筛选器不应写扩展名');
  assert.strictEqual(fakeEl('includeDirs').checked, true, '文件夹筛选器要勾包含文件夹');

  // modified: 套用「局部映射」的旧方案时，不能从默认组合里带出没写的规则。
  run(`S.state = {default_enabled:{a:true,b:true,c:true}, default_params:{},
    rules:[{id:'a'},{id:'b'},{id:'c'}]};
  S.presets = [{name:'只开a', enabled:{a:true}, params:{}}];
  renderRules=()=>{}; schedulePreview=()=>{}; toast=()=>{};`);
  fakeEl('presetSel').value = '只开a';
  run('loadPreset()');
  assert.strictEqual(run('S.enabled.a'), true, '方案里写的规则要开');
  assert.strictEqual(run('S.enabled.b'), false, '未写的规则不能被默认组合补成开启');
  assert.strictEqual(run('S.enabled.c'), false);
  // modified: 首屏三入口（选择文件 / 粘贴路径 / 拖动路径）必须都在，且不能退回
  // 「请双击 目录助手.bat」那种用户找不到东西的文案。
  assert.strictEqual(run('typeof pickFiles'), 'function', '缺少「选择文件」入口');
  assert.strictEqual(run('typeof pastePath'), 'function', '缺少「粘贴路径」入口');
  assert.strictEqual(run('typeof openBridge'), 'function', '缺少「拖动路径」入口');
  assert(!html.includes('请双击'), '空状态不应再让用户自己去项目目录找 bat');

  run('toast=(m,k)=>{ _toastMsg=m; }; _toastMsg="";');
  await run('pastePath()');   // 桩里没有 navigator → 走「读不到剪贴板」降级分支
  assert(run('_toastMsg').includes('Ctrl+V'), '剪贴板不可用时应指引按 Ctrl+V');

  assert.strictEqual(run("parsePaths('\"D:\\\\a\\\\b.mp4\"\\nD:\\\\c\\\\d.txt').length"), 2,
                     '粘贴多行路径要全部解析出来');

  // modified: 粘贴单个目录 → 自动扫描并切换根目录，不用再点「扫描」。
  fakeEl('path').value = '';
  context.fetch = async () => ({ok: true, json: async () => ({
    ok: true, mode: 'scan', root: 'D:\\资料', sid: 's2', count: 3, truncated: false
  })});
  run(`S.rows=[]; S.root=''; S.sid=''; renderRows=()=>{}; updateStatFromRows=()=>{};
       preview=async()=>{ _previewed=true; }; toast=(m)=>{ _toastMsg=m; };
       _toastMsg=''; _previewed=false;`);
  await run("addPathsSmart(['D:\\\\资料'])");
  assert.strictEqual(fakeEl('path').value, 'D:\\资料', '粘贴目录后路径框要切过去');
  assert.strictEqual(run('S.root'), 'D:\\资料', '根目录要跟着切换');
  assert.strictEqual(run('_previewed'), true, '自动扫描后要出预览');
  assert(run('_toastMsg').includes('已自动扫描'), '应提示自动扫描了几项');

  // modified: 目录授权：全局开关回显 + 每行可编辑
  run(`S.state = {trusted_roots:['D:\\\\资料'], trust_non_system_drives:true,
                   system_drive:'C:'}; _authEditing=-1;`);
  run('renderAuth()');
  assert.strictEqual(fakeEl('trustOtherDrives').checked, true, '全局开关要回显');
  assert.strictEqual(fakeEl('sysDrive').textContent, 'C:');
  assert(run("$('authList').innerHTML.includes('编辑')"), true, '每行要有「编辑」按钮');
  run('_authEditing = 0; renderAuth();');
  assert(run("$('authList').innerHTML.includes('auth-edit')"), true,
         '编辑态要渲染成输入框');
  run('_authEditing = -1; renderAuth();');

  // modified: 执行后的回显重扫必须带 keep_batch，否则下一批不会自动换新清单
  let scanBody = null;
  context.fetch = async (url, opt) => {
    scanBody = JSON.parse(opt.body);
    return {ok: true, json: async () => ({
      ok: true, root: 'D:\\tmp', sid: 's3', count: 0, items: [], truncated: false
    })};
  };
  fakeEl('path').value = 'D:\\tmp';
  run(`S.root='D:\\tmp'; S.sid=''; renderRows=()=>{};
       updateStatFromRows=()=>{}; toast=()=>{};`);
  await run('scan(true, true)');
  assert.strictEqual(scanBody.keep_batch, true, '回显重扫要保留批次标记');

  // modified: 媒体页新特性——模板补零、照片时差、拍摄时间排序、标签体检文案
  assert.strictEqual(
    run("expandMediaTpl('{track:2}_{disc:2}_{artist}', {name:'a.mp3', track:'3', disc:'1', artist:'张三'}, 0, 1, 'music')"),
    '03_01_张三', '曲目/碟号可用 {track:2} 补零');
  assert.strictEqual(
    run("expandMediaTpl('{track:2}', {name:'a.mp3', track:''}, 0, 1, 'music')"),
    '', '空值不应被当成数字补零');
  assert.strictEqual(
    run("expandMediaTpl('{track}_{artist}_{title}', {name:'rice.m4a', title:'稻香'}, 0, 1, 'music')"),
    '稻香', '缺项时不留多余下划线');
  assert.strictEqual(
    run("expandMediaTpl('{artist} - {title}', {name:'a.flac', title:'晴天', artist:''}, 0, 1, 'music')"),
    '晴天', '缺项时不留多余横线');
  assert.strictEqual(
    run("expandMediaTpl('{artist} - {album} - {title}', {name:'a.flac', title:'晴天', artist:'周杰伦', album:''}, 0, 1, 'music')"),
    '周杰伦 - 晴天', '中间项缺失只保留一个分隔符');
  assert.strictEqual(
    run("expandMediaTpl('{track:2}_{disc:2}_{artist} - {title}', {name:'rice.m4a', title:'稻香', disc:'5'}, 0, 1, 'music')"),
    '05_稻香', '两段分隔符相邻时合并成第一个（下划线优先）');
  assert.strictEqual(
    run("expandMediaTpl('{artist}_{title}', {name:'a.flac', title:'晴天', artist:'A_B'}, 0, 1, 'music')"),
    'A_B_晴天', '没有缺项时不改动标签里的原有字符');
  fakeEl('photoShift').value = '60';
  assert.strictEqual(
    run("expandMediaTpl('{date}_{time}', {name:'a.jpg', taken:'2026-05-01 08:15:30', mtime:0}, 0, 1, 'photo')"),
    '2026-05-01_091530', '照片时差 +60 分钟要同时作用于日期和时间');
  assert.strictEqual(
    run("expandMediaTpl('{date}_{time}', {name:'a.jpg', taken:'2026-05-01 08:15:30', mtime:0}, 0, 1, 'music')"),
    '2026-05-01_081530', '音乐页不应套用照片时差');
  fakeEl('photoShift').value = '0';
  const photoOrder = Array.from(run(
    "sortPhotoItems([{name:'late.jpg', taken:'', mtime:1800000000}, {name:'early.jpg', taken:'2026-05-01 08:00:00', mtime:0}]).map(x => x.name)"));
  assert.deepStrictEqual(photoOrder, ['early.jpg', 'late.jpg'], '照片按拍摄时间排序（无时间用 mtime 兜底）');
  assert.strictEqual(
    run("healthText({no_meta:2, title:1, artist:3, album:0, track:1, year:0})"),
    '标签体检：无标签 2、缺标题 1、缺歌手 3、缺曲目 1');

  // modified: 命名模板示例、自定义新增/编辑/删除与示例预览
  run("initTemplates()");
  assert(run("allTemplates('photo').length") >= 8, '照片预设模板至少 8 个');
  assert(run("allTemplates('music').length") >= 10, '音乐预设模板至少 10 个');
  assert.strictEqual(run("tplSample('photo', '{date}_{time}_{seq:3}')"),
    '2026-05-01_081530_001.jpg', '照片模板示例预览');
  assert.strictEqual(run("tplSample('music', '{track:2}_{artist}_{title}')"),
    '03_周杰伦_晴天.mp3', '音乐模板示例预览');
  run("TPL_MGR.kind='music'; TPL_MGR.editId=null; $('tplName').value='我的歌名模板'; $('tplStr').value='{artist} - {title}'; saveTplForm();");
  assert.strictEqual(run("TPL_CUSTOM.music.length"), 1);
  assert.strictEqual(run("TPL_CUSTOM.music[0].tpl"), '{artist} - {title}');
  assert(JSON.parse(storage['rename-tpls-v1']).music[0].name === '我的歌名模板', '模板要持久化到 localStorage');
  // 同名再保存 = 覆盖更新（不再新增第二条）
  run("$('tplName').value='我的歌名模板'; $('tplStr').value='{artist} - {track:2} - {title}'; saveTplForm();");
  assert.strictEqual(run("TPL_CUSTOM.music.length"), 1);
  assert.strictEqual(run("TPL_CUSTOM.music[0].tpl"), '{artist} - {track:2} - {title}');
  // 编辑：改名称与内容
  run("TPL_MGR.editId = TPL_CUSTOM.music[0].id; $('tplName').value='我的模板2'; $('tplStr').value='{title}'; saveTplForm();");
  assert.strictEqual(run("TPL_CUSTOM.music[0].name"), '我的模板2');
  // 删除
  run("deleteTplForm();");
  assert.strictEqual(run("TPL_CUSTOM.music.length"), 0);
  // 选用模板会写进输入框与上次状态
  fakeEl('photoTpl').value = '';
  run("setTpl('photo', '{date}_{seq:3}', false);");
  assert.strictEqual(fakeEl('photoTpl').value, '{date}_{seq:3}');
  assert.strictEqual(JSON.parse(storage['rename-tpl-state-v1']).photo, '{date}_{seq:3}');

  console.log('frontend tests: OK');
})().catch(e => { console.error(e); process.exitCode = 1; });
