'use strict';

const $ = id => document.getElementById(id);
const state = {
  token: '', photos: [], entries: [], dates: {}, events: {}, reviews: {},
  activeIndex: 1, previewSequence: 0, previewURL: null, font: null,
  testMode: false, excluded: [], unassigned: [], emptyDates: [],
  libraryLimit: 120, selected: new Set(), visiblePaths: [], scanning: false, arranging: false
};
const controls = ['photo-dir', 'start', 'end', 'orientation', 'fit', 'mapping-mode', 'per-day', 'hold-days'];
let resolveSequence = 0;
let changeTimer;
let sessionRefresh;

const iso = date => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
const element = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};
const filename = path => path.split(/[\\/]/).pop();

function tooltip(node, text) {
  node.title = text;
  return node;
}

const selectTooltipUpdates = new Map();

function selectTooltips(id, descriptions) {
  const select = $(id);
  for (const option of select.options) option.title = descriptions[option.value] || '';
  const update = () => { select.title = descriptions[select.value] || ''; };
  selectTooltipUpdates.set(id, update);
  select.addEventListener('change', update);
  update();
}

for (const [id, text] of Object.entries({
  'choose-directory': '打开系统文件夹选择器；读取时也会递归查找所有子目录。',
  scan: '重新读取当前文件夹及其所有子目录中的照片。',
  'whole-year': '把日期范围设置为所填年份的 1 月 1 日至 12 月 31 日，并重新安排照片。',
  'per-day': '每个日期生成的照片数量；文件会按 YYYYMMDD-编号.bmp 命名。',
  'hold-days': '仅“每张连续使用多天”模式生效，表示同一组照片连续显示多少天。',
  resolve: '按当前日期范围和分配方式重新计算安排；已有手工调整会保留为固定日期。',
  'initialize-exif': '按照片的 EXIF 拍摄月日匹配日历日期，会替换现有日期安排；未匹配照片保留为待安排。',
  'output-dir': '生成的 BMP、配置和清单会写入这里；建议使用新的独立目录。',
  generate: '先校验当前安排，再把日历图片写入输出目录。',
  'date-overview': '快速跳转到已经安排照片的日期。',
  'item-fit': '只调整当前选中的日期照片，不影响其他照片。',
  'focus-x': '铺满画面时，决定优先保留照片的水平位置。',
  'focus-y': '铺满画面时，决定优先保留照片的垂直位置。',
  zoom: '仅“铺满画面”时可用；放大后可配合焦点调整裁切位置。'
})) tooltip($(id), text);

selectTooltips('fit', {
  auto: '根据照片比例自动选择完整显示或铺满画面。',
  cover: '填满画布，超出画面的部分会被裁掉。',
  contain: '完整保留照片，空余区域会显示背景。'
});
selectTooltips('mapping-mode', {
  manual: '完全按手工安排，允许某些日期没有照片。',
  strict: '按顺序安排；照片不足以覆盖全部日期时停止并提示补图。',
  cycle: '按顺序安排；照片用完后从第一张重新循环。',
  hold: '按顺序安排，并让同一组照片连续显示指定天数。'
});
selectTooltips('export-policy', {
  require_all: '每个日期都必须有照片，存在空日期时不生成。',
  assigned_only: '只生成已有照片的日期，空日期会被跳过。'
});

for (const [action, text] of Object.entries({
  favorite: '批量加入收藏。收藏只用于筛选，不会自动安排到日期。',
  required: '批量标记为必选。必选只用于人工筛选，不会自动安排到日期。',
  keep: '取消弃用，并放回待安排列表。',
  exclude: '从当前日历的所有日期移除，但不会删除磁盘上的原文件。',
  clear: '清除当前勾选，不修改照片状态。'
})) tooltip(document.querySelector(`[data-bulk="${action}"]`), text);

function userMessage(message) {
  return String(message).replace(/cycle 循环模式/g, '循环使用照片').replace(/cycle 模式/g, '循环规则');
}

function status(message, error = false) {
  $('status').textContent = userMessage(message);
  $('status').classList.toggle('error', error);
}

function showWarnings(warnings) {
  const host = $('warnings');
  host.replaceChildren();
  const messages = [...new Set(warnings.map(message =>
    /8\.3|长文件名|按数字编号/.test(message)
      ? '这些图片需配合按日期读取的设备固件使用。'
      : userMessage(message)
  ))];
  for (const message of messages) {
    const skipped = message.match(/^已跳过 (\d+) 个不支持的文件（([^）]+)）:\s*(.*)$/s);
    if (!skipped) {
      host.append(element('div', 'warning-line', message));
      continue;
    }
    const details = element('details', 'warning-details');
    details.append(element('summary', '', `已跳过 ${skipped[1]} 个不支持的文件`));
    details.append(element('div', 'warning-note', skipped[2]));
    details.append(element('div', 'warning-files', skipped[3].split('、').join('\n')));
    host.append(details);
  }
}

function previewNotice(message, detail = '') {
  ++state.previewSequence;
  $('preview').hidden = true;
  $('empty-preview').hidden = false;
  $('empty-preview').querySelector('p').textContent = message;
  $('empty-preview').querySelector('small').textContent = detail;
}

async function refreshSession() {
  if (!sessionRefresh) {
    sessionRefresh = fetch('/api/defaults')
      .then(async response => {
        if (!response.ok) throw new Error('本地服务已重启，请刷新页面。');
        const defaults = await response.json();
        state.token = defaults.token;
      })
      .finally(() => { sessionRefresh = null; });
  }
  await sessionRefresh;
}

async function api(url, body, retrySession = true) {
  const response = await fetch(url, body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-PhotoPainter-Token': state.token},
    body: JSON.stringify(body)
  });
  if (response.status === 403 && body !== undefined && retrySession) {
    await refreshSession();
    return api(url, body, false);
  }
  if (!response.ok) {
    let message;
    try { message = (await response.json()).error; } catch { message = `请求失败（${response.status}）`; }
    throw new Error(message);
  }
  return response;
}

async function run(action) {
  try { await action(); } catch (error) { status(error.message, true); }
}

async function runArrangement(action) {
  if (state.arranging) return;
  state.arranging = true;
  $('day-photos').setAttribute('aria-busy', 'true');
  $('arrangement-status').textContent = '正在保存调整…';
  try {
    await action();
    $('arrangement-status').textContent = '已更新。';
  } catch (error) {
    $('arrangement-status').textContent = '更新失败：' + userMessage(error.message);
    status(error.message, true);
  } finally {
    state.arranging = false;
    $('day-photos').setAttribute('aria-busy', 'false');
  }
}

function config() {
  return {
    version: 1, photo_dir: $('photo-dir').value.trim(), start_date: $('start').value,
    end_date: $('end').value, orientation: $('orientation').value, fit: $('fit').value,
    mapping_mode: $('mapping-mode').value, photos_per_day: Number($('per-day').value),
    hold_days: Number($('hold-days').value), excluded_photos: [...state.excluded],
    unassigned_photos: [...state.unassigned], photo_reviews: structuredClone(state.reviews),
    export_policy: $('export-policy').value, dates: structuredClone(state.dates),
    events: structuredClone(state.events), ...(state.font ? {font: state.font} : {})
  };
}

function applyConfig(value) {
  ++resolveSequence;
  clearTimeout(changeTimer);
  $('initialization-report').replaceChildren();
  state.excluded = [...(value.excluded_photos || [])];
  state.unassigned = [...(value.unassigned_photos || [])];
  state.reviews = structuredClone(value.photo_reviews || {});
  state.selected.clear();
  $('export-policy').value = value.export_policy || 'require_all';
  state.font = value.font || null;
  for (const [key, id] of Object.entries({photo_dir: 'photo-dir', start_date: 'start', end_date: 'end', orientation: 'orientation', fit: 'fit', mapping_mode: 'mapping-mode', photos_per_day: 'per-day', hold_days: 'hold-days'})) {
    if (value[key] !== undefined) $(id).value = value[key];
  }
  for (const update of selectTooltipUpdates.values()) update();
  state.dates = structuredClone(value.dates || {});
  state.events = structuredClone(value.events || {});
  $('active-date').value = value.start_date;
  updatePhotoDirectoryControls();
  dateBounds();
}

function updatePhotoDirectoryControls() {
  $('scan').disabled = state.scanning || !$('photo-dir').value.trim();
  $('choose-directory').disabled = state.scanning;
}

function setScanning(active) {
  state.scanning = active;
  $('scan').textContent = active ? '读取中…' : '读取';
  $('scan-state').hidden = !active;
  $('photo-library').setAttribute('aria-busy', String(active));
  updatePhotoDirectoryControls();
  if (!active) return;
  $('library-info').textContent = '正在扫描文件夹和子目录…';
  status('正在读取照片。照片较多时会久一点。');
  const loading = element('div', 'scan-loading');
  loading.append(element('div', 'scan-spinner'), element('strong', '', '正在整理照片'), element('span', '', '正在读取拍摄时间和相似照片信息'));
  $('photo-library').replaceChildren(loading);
  $('show-more').hidden = true;
}

function dateBounds() {
  const input = $('active-date');
  input.min = $('start').value;
  input.max = $('end').value;
  if (!input.value || input.value < input.min || input.value > input.max) input.value = input.min;
}

function thumb(path, size = 320) {
  return `/api/thumbnail?size=${size}&path=${encodeURIComponent(path)}`;
}

function listForDay() {
  return state.entries.filter(entry => entry.date === $('active-date').value);
}

function dateRange() {
  const days = [], end = $('end').value;
  let day = $('start').value;
  if (!day || !end || day > end) return days;
  while (day <= end) {
    days.push(day);
    if (day === end) break;
    const date = new Date(day + 'T12:00:00');
    date.setDate(date.getDate() + 1);
    day = iso(date);
  }
  return days;
}

function freezeSchedule() {
  const dates = Object.fromEntries(dateRange().map(day => [day, []]));
  if ($('mapping-mode').value === 'manual') {
    for (const day of Object.keys(dates)) {
      dates[day] = structuredClone(state.dates[day] || []).map(item =>
        typeof item === 'string' ? {path: item, fit: $('fit').value, focus: [.5, .5], zoom: 1} : item
      );
    }
    state.dates = dates;
    return;
  }
  for (const entry of state.entries) {
    if (dates[entry.date]) dates[entry.date].push({path: entry.source, fit: entry.fit || $('fit').value, focus: [...(entry.focus || [.5, .5])], zoom: entry.zoom || 1});
  }
  state.dates = dates;
  $('mapping-mode').value = 'manual';
}

function manualDay() {
  const day = $('active-date').value;
  if (!state.dates[day]) state.dates[day] = listForDay().map(entry => ({path: entry.source, fit: entry.fit || $('fit').value, focus: entry.focus || [.5, .5], zoom: entry.zoom || 1}));
  return state.dates[day];
}

function syncUnassigned() {
  const used = new Set(Object.values(state.dates).flat().map(photo => typeof photo === 'string' ? photo : photo.path));
  state.unassigned = [...new Set([...state.photos.map(photo => photo.path), ...state.unassigned])]
    .filter(path => !used.has(path) && !state.excluded.includes(path));
}

function review(path) {
  return state.reviews[path] || {favorite: false, required: false};
}

function setReview(path, key, value) {
  const next = {...review(path), [key]: value};
  if (next.favorite || next.required) state.reviews[path] = next;
  else delete state.reviews[path];
}

async function excludePhoto(path) {
  freezeSchedule();
  for (const day of Object.keys(state.dates)) state.dates[day] = state.dates[day].filter(photo => photo.path !== path);
  if (!state.excluded.includes(path)) state.excluded.push(path);
  setReview(path, 'required', false);
  syncUnassigned();
  await resolve();
}

async function restorePhoto(path) {
  freezeSchedule();
  state.excluded = state.excluded.filter(item => item !== path);
  state.unassigned.push(path);
  syncUnassigned();
  await resolve();
}

async function addToDay(path) {
  if (state.excluded.includes(path)) await restorePhoto(path);
  freezeSchedule();
  const items = manualDay();
  items.push({path, fit: $('fit').value, focus: [.5, .5], zoom: 1});
  state.activeIndex = items.length;
  syncUnassigned();
  await resolve();
}

function usageByPath() {
  const usage = new Map();
  for (const entry of state.entries) {
    const current = usage.get(entry.source) || {count: 0, dates: new Set()};
    current.count += 1;
    current.dates.add(entry.date);
    usage.set(entry.source, current);
  }
  return usage;
}

function filteredPhotos(usage) {
  const filter = $('library-filter').value;
  const query = $('library-search').value.trim().toLocaleLowerCase();
  return state.photos.filter(photo => {
    const assigned = usage.get(photo.path)?.count || 0;
    const excluded = state.excluded.includes(photo.path);
    const marks = review(photo.path);
    if (query && !photo.name.toLocaleLowerCase().includes(query)) return false;
    if (filter === 'excluded') return excluded;
    if (filter === 'assigned') return !excluded && assigned > 0;
    if (filter === 'unassigned') return !excluded && assigned === 0;
    if (filter === 'favorite') return marks.favorite;
    if (filter === 'required') return marks.required;
    if (filter === 'similar') return Boolean(photo.similar_group);
    return true;
  });
}

function captureText(photo) {
  return photo.captured_at ? photo.captured_at.replace('T', ' ') : (photo.exif_error || '无 EXIF 拍摄日期');
}

function groupPhotos(photos) {
  const groups = new Map();
  for (const photo of photos) {
    const day = photo.captured_at?.slice(0, 10);
    const key = photo.burst_group ? `burst:${photo.burst_group}` : photo.similar_group ? `similar:${photo.similar_group}` : `day:${day || '无拍摄日期'}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(photo);
  }
  const priority = key => key.startsWith('burst:') ? 0 : key.startsWith('similar:') ? 1 : 2;
  return new Map([...groups].sort(([left], [right]) => priority(left) - priority(right)));
}

function openLarge(photo) {
  $('large-photo').src = thumb(photo.path, 1280);
  $('large-caption').textContent = `${photo.name} · ${captureText(photo)}`;
  $('photo-dialog').showModal();
}

function updateBulkBar() {
  $('bulk-actions').hidden = state.selected.size === 0;
  $('selected-count').textContent = `已选 ${state.selected.size} 张`;
  const visible = state.visiblePaths;
  $('select-visible').checked = visible.length > 0 && visible.every(path => state.selected.has(path));
  $('select-visible').indeterminate = visible.some(path => state.selected.has(path)) && !visible.every(path => state.selected.has(path));
}

function makePhotoCard(photo, usage) {
  const excluded = state.excluded.includes(photo.path);
  const marks = review(photo.path);
  const info = usage.get(photo.path) || {count: 0, dates: new Set()};
  const card = element('article', `library-card${excluded ? ' excluded' : ''}${state.selected.has(photo.path) ? ' checked' : ''}`);
  const media = element('div', 'card-media');
  const imageButton = element('button', 'card-image-button');
  imageButton.title = '查看大图';
  const image = element('img', 'card-image');
  image.src = thumb(photo.path, 320); image.alt = photo.name; image.loading = 'lazy';
  imageButton.append(image); imageButton.onclick = () => openLarge(photo);
  const checkbox = element('input', 'card-check');
  checkbox.type = 'checkbox'; checkbox.checked = state.selected.has(photo.path); checkbox.setAttribute('aria-label', `选中 ${photo.name}`);
  checkbox.onchange = () => { checkbox.checked ? state.selected.add(photo.path) : state.selected.delete(photo.path); displayLibrary(); };
  const badges = element('div', 'card-badges');
  if (photo.burst_group) badges.append(element('span', 'card-badge', `连拍 ${photo.burst_size}`));
  if (photo.similar_group) badges.append(element('span', 'card-badge', `相似 ${photo.similar_size}`));
  if (marks.favorite) badges.append(element('span', 'card-badge', '★ 已收藏'));
  if (marks.required) badges.append(element('span', 'card-badge', '必选'));
  media.append(imageButton, checkbox, badges);

  const body = element('div', 'card-body');
  body.append(element('div', 'photo-name', photo.name), element('div', 'photo-metadata', captureText(photo)));
  const cardState = element('div', 'card-state');
  cardState.append(element('span', '', excluded ? '已弃用' : info.count ? '已安排' : '待安排'), element('span', 'usage-count', `使用 ${info.count} 次`));
  body.append(cardState);
  const actions = element('div', 'card-actions');
  const favorite = element('button', marks.favorite ? 'active' : '', marks.favorite ? '★ 已收藏' : '☆ 收藏');
  tooltip(favorite, marks.favorite ? '取消收藏；不会改变日期安排。' : '加入收藏，便于之后筛选；不会自动安排到日期。');
  favorite.onclick = () => { setReview(photo.path, 'favorite', !marks.favorite); displayLibrary(); };
  const required = element('button', marks.required ? 'active' : '', marks.required ? '✓ 必选' : '设为必选');
  tooltip(required, marks.required ? '取消必选标记；不会改变日期安排。' : '标记为必选，便于人工筛选；不会自动安排到日期。');
  required.disabled = excluded;
  required.onclick = () => { setReview(photo.path, 'required', !marks.required); displayLibrary(); };
  const add = element('button', '', '加入当天');
  tooltip(add, '把这张照片追加到右侧当前日期的末尾。');
  add.disabled = excluded;
  add.onclick = () => run(() => addToDay(photo.path));
  const discard = element('button', 'exclude', excluded ? '恢复到待安排' : '弃用（仅当前日历）');
  tooltip(discard, excluded ? '恢复到待安排列表，不会自动加入日期。' : '从当前日历的所有日期移除，但不会删除磁盘上的原文件。');
  discard.onclick = () => run(() => excluded ? restorePhoto(photo.path) : excludePhoto(photo.path));
  actions.append(favorite, required, add, discard); body.append(actions); card.append(media, body);
  return card;
}

function displayLibrary() {
  const host = $('photo-library');
  host.replaceChildren();
  const usage = usageByPath();
  const matching = filteredPhotos(usage);
  const initial = matching.slice(0, state.libraryLimit);
  const burstGroups = new Set(initial.map(photo => photo.burst_group).filter(Boolean));
  const similarGroups = new Set(initial.filter(photo => !photo.burst_group).map(photo => photo.similar_group).filter(Boolean));
  const shownSet = new Set(initial.map(photo => photo.path));
  for (const photo of matching) {
    if (burstGroups.has(photo.burst_group) || (!photo.burst_group && similarGroups.has(photo.similar_group))) shownSet.add(photo.path);
  }
  const shown = matching.filter(photo => shownSet.has(photo.path));
  state.visiblePaths = shown.map(photo => photo.path);
  for (const path of [...state.selected]) if (!state.photos.some(photo => photo.path === path)) state.selected.delete(path);
  const groups = groupPhotos(shown);
  for (const [key, photos] of groups) {
    const section = element('section', 'photo-group');
    const heading = element('div', 'group-heading');
    const copy = element('div');
    let title, subtitle;
    if (key.startsWith('burst:')) {
      title = `连拍组 · ${captureText(photos[0]).slice(0, 16)}`;
      subtitle = `${photos.length} 张，拍摄间隔不超过 15 秒。`;
    } else if (key.startsWith('similar:')) {
      if (photos.length === 1 && Number(photos[0].similar_size || 0) > 1) {
        title = '相似照片提示';
        subtitle = `另有 ${Number(photos[0].similar_size) - 1} 张相似照片，显示在其他连拍组。`;
      } else {
        title = '相似照片组'; subtitle = `${photos.length} 张照片内容相近。`;
      }
    } else {
      title = key.slice(4); subtitle = photos.length > 1 ? `${photos.length} 张照片` : '单张照片';
    }
    copy.append(element('h3', '', title), element('p', '', subtitle));
    const selectGroup = element('button', 'group-action', '选择整组');
    selectGroup.onclick = () => { photos.forEach(photo => state.selected.add(photo.path)); displayLibrary(); };
    heading.append(copy, selectGroup);
    const grid = element('div', 'photo-grid');
    photos.forEach(photo => grid.append(makePhotoCard(photo, usage)));
    section.append(heading, grid); host.append(section);
  }
  if (!matching.length) host.append(element('div', 'library-empty', state.photos.length ? '没有符合当前条件的照片。' : '照片会在这里铺开。先选一个文件夹吧。'));
  $('show-more').hidden = matching.length <= shown.length;
  $('show-more').textContent = `显示更多（还有 ${Math.max(0, matching.length - shown.length)} 张）`;
  const bursts = new Set(state.photos.filter(photo => photo.burst_group).map(photo => photo.burst_group)).size;
  const similar = new Set(state.photos.filter(photo => photo.similar_group).map(photo => photo.similar_group)).size;
  $('selection-summary').textContent = `${matching.length} / ${state.photos.length} 张 · ${bursts} 组连拍 · ${similar} 组相似`;
  updateBulkBar();
}

function displayOverview() {
  const counts = new Map();
  for (const entry of state.entries) counts.set(entry.date, (counts.get(entry.date) || 0) + 1);
  const select = $('date-overview');
  select.replaceChildren(element('option', '', '选择有照片的日期'));
  select.firstChild.value = '';
  for (const [day, count] of [...counts].sort()) {
    const option = element('option', '', `${day} · ${count} 张`); option.value = day; select.append(option);
  }
  select.value = counts.has($('active-date').value) ? $('active-date').value : '';
  $('empty-dates').replaceChildren(document.createTextNode(`已安排 ${counts.size} 天 · 空日期 ${state.emptyDates.length} 天`));
  if (state.emptyDates.length) {
    const button = element('button', '', '查看首个空日期');
    button.onclick = () => { $('active-date').value = state.emptyDates[0]; $('active-date').onchange(); };
    $('empty-dates').append(button);
  }
}

function updateSliderLabels() {
  $('focus-x-value').value = Math.round(Number($('focus-x').value) * 100) + '%';
  $('focus-y-value').value = Math.round(Number($('focus-y').value) * 100) + '%';
  $('zoom-value').value = Number($('zoom').value).toFixed(2) + '×';
}

function displayDay() {
  const entries = listForDay();
  if (!entries.some(entry => entry.index === state.activeIndex)) state.activeIndex = entries[0]?.index || 1;
  const host = $('day-photos'); host.replaceChildren();
  for (const [position, entry] of entries.entries()) {
    const row = element('div', `photo-row${entry.index === state.activeIndex ? ' selected' : ''}`);
    const select = element('button', 'photo-select');
    const image = element('img'); image.src = thumb(entry.source); image.alt = '原始照片缩略图';
    select.append(image, element('span', '', `${position + 1}. ${filename(entry.source)}`));
    select.onclick = () => { state.activeIndex = entry.index; displayDay(); run(preview); };
    row.append(select);
    const actions = element('div', 'row-actions');
    for (const [label, action] of [['↑', -1], ['↓', 1], ['×', 0]]) {
      const button = element('button', '', label);
      tooltip(button, action === -1 ? '在当天顺序中上移一位。' : action === 1 ? '在当天顺序中下移一位。' : '只从当前日期移除，照片仍保留在待安排列表。');
      button.disabled = action === -1 && position === 0 || action === 1 && position === entries.length - 1;
      button.onclick = () => runArrangement(async () => {
        freezeSchedule(); const items = manualDay();
        if (action === 0) items.splice(position, 1);
        else [items[position], items[position + action]] = [items[position + action], items[position]];
        state.activeIndex = Math.max(1, position + 1 + action); syncUnassigned(); await resolve();
      });
      actions.append(button);
    }
    row.append(actions);
    const move = element('div', 'move-photo');
    const destination = element('input'); destination.type = 'date'; destination.min = $('start').value; destination.max = $('end').value; destination.value = $('active-date').value;
    tooltip(destination, '选择要把这张照片移动到的日期。');
    const moveButton = element('button', '', '移到');
    tooltip(moveButton, '从当前日期移除，并追加到所选日期。');
    moveButton.onclick = () => runArrangement(async () => {
      const target = destination.value;
      if (!target || target < $('start').value || target > $('end').value) throw new Error('请选择日期范围内的目标日期。');
      if (target === $('active-date').value) return;
      freezeSchedule(); const item = manualDay().splice(position, 1)[0]; state.dates[target].push(item); syncUnassigned(); await resolve();
    });
    const discard = element('button', '', '弃用');
    tooltip(discard, '从整个当前日历中移除这张照片，但不会删除磁盘上的原文件。');
    discard.onclick = () => runArrangement(() => excludePhoto(entry.source));
    move.append(destination, moveButton, discard); row.append(move); host.append(row);
  }
  if (!entries.length) host.append(element('p', 'muted', '这一天尚未安排照片，请从照片工作区添加。'));
  const chosen = entries.find(entry => entry.index === state.activeIndex);
  $('crop-controls').hidden = !chosen;
  if (chosen) {
    $('focus-x').value = chosen.focus?.[0] ?? .5; $('focus-y').value = chosen.focus?.[1] ?? .5;
    $('zoom').value = chosen.zoom || 1; $('item-fit').value = chosen.fit || $('fit').value;
    $('zoom').disabled = $('item-fit').value !== 'cover'; if ($('zoom').disabled) $('zoom').value = 1; updateSliderLabels();
  }
  const event = state.events[$('active-date').value] || {};
  $('event-text').value = event.text || ''; $('event-color').value = event.color || 'black';
  $('preview-title').textContent = $('active-date').value || '你的照片，你的日历';
  $('previous').disabled = $('active-date').value <= $('start').value;
  $('next').disabled = $('active-date').value >= $('end').value;
  displayOverview();
}

async function scan() {
  const directory = $('photo-dir').value.trim();
  if (!directory) throw new Error('请先选择照片文件夹。');
  setScanning(true);
  previewNotice('正在读取照片…', '照片较多时会久一点');
  try {
    const result = await (await api('/api/photos?directory=' + encodeURIComponent(directory))).json();
    state.photos = result.photos; state.selected.clear(); displayLibrary();
    const bursts = new Set(state.photos.filter(photo => photo.burst_group).map(photo => photo.burst_group)).size;
    const similar = new Set(state.photos.filter(photo => photo.similar_group).map(photo => photo.similar_group)).size;
    $('library-info').textContent = `已读取 ${state.photos.length} 张，识别 ${bursts} 组连拍、${similar} 组相似照片。`;
    showWarnings(result.warnings || []); status(`已读取 ${state.photos.length} 张照片。`);
  } catch (error) {
    state.photos = [];
    displayLibrary();
    throw error;
  } finally {
    setScanning(false);
  }
}

async function resolve(snapshot = null) {
  dateBounds();
  const sequence = ++resolveSequence;
  const requested = structuredClone(snapshot || config());
  const fingerprint = JSON.stringify(config());
  previewNotice('正在更新日期安排…');
  try {
    const result = await (await api('/api/resolve', {config: requested})).json();
    if (sequence !== resolveSequence || fingerprint !== JSON.stringify(config())) return;
    const normalized = result.config;
    state.excluded = [...(normalized.excluded_photos || [])];
    state.unassigned = [...(normalized.unassigned_photos || [])];
    state.reviews = structuredClone(normalized.photo_reviews || {});
    state.dates = requested.mapping_mode === 'manual'
      ? structuredClone(normalized.dates || {})
      : Object.fromEntries(Object.keys(requested.dates || {}).filter(day => Object.hasOwn(normalized.dates || {}, day)).map(day => [day, structuredClone(normalized.dates[day])]));
    state.entries = result.entries;
    state.emptyDates = result.empty_dates || dateRange().filter(day => !state.entries.some(entry => entry.date === day));
    showWarnings(result.warnings || []); displayDay(); displayLibrary();
    status(`已安排 ${new Set(state.entries.map(entry => entry.date)).size} 天，共 ${state.entries.length} 张图片。`);
    await preview();
  } catch (error) {
    if (sequence === resolveSequence) { previewNotice('暂时无法生成预览', userMessage(error.message)); throw error; }
  }
}

async function preview() {
  previewNotice('正在生成预览…', '正在更新照片和日期');
  const sequence = state.previewSequence;
  const entry = listForDay().find(item => item.index === state.activeIndex);
  if (!entry) { previewNotice('这一天尚未安排照片', '请从照片工作区添加照片'); return; }
  const response = await api('/api/preview', {config: config(), date: $('active-date').value, index: state.activeIndex});
  const blob = await response.blob(); if (sequence !== state.previewSequence) return;
  const url = URL.createObjectURL(blob); if (state.previewURL) URL.revokeObjectURL(state.previewURL); state.previewURL = url;
  $('preview').onload = () => { if (sequence === state.previewSequence && state.previewURL === url) { $('preview').hidden = false; $('empty-preview').hidden = true; } };
  $('preview').src = url;
}

$('scan').onclick = () => run(async () => { await scan(); await resolve(); });
$('choose-directory').onclick = () => run(async () => {
  const response = await api('/api/select-directory', {initial: $('photo-dir').value.trim()});
  const result = await response.json();
  if (!result.directory) return;
  $('photo-dir').value = result.directory;
  $('photo-dir').dispatchEvent(new Event('change'));
  updatePhotoDirectoryControls();
  $('library-info').textContent = '已选择文件夹，点击“读取”载入照片。';
  status('已选择照片文件夹。');
});
$('resolve').onclick = () => run(() => resolve());
$('show-more').onclick = () => { state.libraryLimit += 120; displayLibrary(); };
$('close-photo').onclick = () => $('photo-dialog').close();
$('photo-dialog').onclick = event => { if (event.target === $('photo-dialog')) $('photo-dialog').close(); };
$('select-visible').onchange = event => { state.visiblePaths.forEach(path => event.target.checked ? state.selected.add(path) : state.selected.delete(path)); displayLibrary(); };
$('library-filter').onchange = () => { state.libraryLimit = 120; displayLibrary(); };
$('library-search').oninput = () => { state.libraryLimit = 120; displayLibrary(); };

$('bulk-actions').onclick = event => run(async () => {
  const action = event.target.dataset.bulk;
  if (!action) return;
  const paths = [...state.selected];
  if (action === 'clear') { state.selected.clear(); displayLibrary(); return; }
  if (action === 'favorite' || action === 'required') paths.forEach(path => setReview(path, action, true));
  if (action === 'keep') {
    freezeSchedule(); state.excluded = state.excluded.filter(path => !state.selected.has(path)); syncUnassigned();
  }
  if (action === 'exclude') {
    freezeSchedule();
    for (const day of Object.keys(state.dates)) state.dates[day] = state.dates[day].filter(photo => !state.selected.has(photo.path));
    paths.forEach(path => { if (!state.excluded.includes(path)) state.excluded.push(path); setReview(path, 'required', false); });
    syncUnassigned();
  }
  state.selected.clear();
  if (action === 'keep' || action === 'exclude') await resolve(); else displayLibrary();
});

$('whole-year').onclick = () => {
  const year = Number($('year').value);
  if (!Number.isInteger(year) || year < 1 || year > 9999) { status('请输入 1 至 9999 的有效年份。', true); return; }
  $('start').value = String(year).padStart(4, '0') + '-01-01'; $('end').value = String(year).padStart(4, '0') + '-12-31'; dateBounds(); run(resolve);
};
$('active-date').onchange = () => { state.activeIndex = 1; displayDay(); run(preview); };
for (const [id, amount] of [['previous', -1], ['next', 1]]) $(id).onclick = () => {
  const date = new Date($('active-date').value + 'T12:00:00'); date.setDate(date.getDate() + amount); $('active-date').value = iso(date); $('active-date').onchange();
};
$('date-overview').onchange = () => { if ($('date-overview').value) { $('active-date').value = $('date-overview').value; $('active-date').onchange(); } };

for (const id of controls) $(id).addEventListener('change', () => {
  previewNotice('正在更新预览…'); ++resolveSequence; dateBounds(); clearTimeout(changeTimer);
  if (id === 'photo-dir') { updatePhotoDirectoryControls(); state.photos = []; state.entries = []; displayLibrary(); displayDay(); previewNotice('照片文件夹已更改', '点击“读取”载入照片'); return; }
  changeTimer = setTimeout(() => run(resolve), 200);
});
for (const id of ['focus-x', 'focus-y', 'zoom', 'item-fit']) $(id).addEventListener(id === 'item-fit' ? 'change' : 'input', () => {
  if ($('item-fit').value !== 'cover') $('zoom').value = 1;
  $('zoom').disabled = $('item-fit').value !== 'cover'; updateSliderLabels();
  const item = manualDay()[state.activeIndex - 1]; if (!item) return;
  item.focus = [Number($('focus-x').value), Number($('focus-y').value)]; item.zoom = Number($('zoom').value); item.fit = $('item-fit').value;
  previewNotice('正在更新预览…'); ++resolveSequence; clearTimeout(changeTimer); changeTimer = setTimeout(() => run(resolve), 250);
});
for (const id of ['event-text', 'event-color']) $(id).addEventListener('input', () => {
  const day = $('active-date').value; if (!day) return;
  const text = $('event-text').value; if (text) state.events[day] = {text, color: $('event-color').value}; else delete state.events[day];
  previewNotice('正在更新预览…'); ++resolveSequence; clearTimeout(changeTimer); changeTimer = setTimeout(() => run(resolve), 400);
});

$('initialize-exif').onclick = () => run(async () => {
  if (!confirm('按拍摄月日重新安排照片？这会替换当前日期分配，保留已弃用照片、收藏与必选标记和日期彩蛋。')) return;
  clearTimeout(changeTimer); const sequence = ++resolveSequence; const requested = config(); const fingerprint = JSON.stringify(requested);
  previewNotice('正在按拍摄月日安排照片…'); $('initialize-exif').disabled = true;
  try {
    const result = await (await api('/api/initialize-exif', {config: requested})).json();
    if (sequence !== resolveSequence || fingerprint !== JSON.stringify(config())) return;
    applyConfig(result.config); state.entries = result.entries; state.emptyDates = result.empty_dates || [];
    const report = result.report || {};
    $('initialization-report').textContent = `已匹配 ${report.matched_photos || 0} 张，安排 ${report.assignments || 0} 张日历图片；${state.emptyDates.length} 天待补图。`;
    showWarnings(result.warnings || []); displayLibrary(); displayDay(); status('已按拍摄月日初始化。'); await preview();
  } finally { $('initialize-exif').disabled = false; }
});

$('generate').onclick = () => run(async () => {
  $('generate').disabled = true;
  try {
    const snapshot = config(), outputDir = $('output-dir').value.trim(); await resolve(snapshot);
    const result = await (await api('/api/generate', {config: snapshot, output_dir: outputDir})).json(); $('progress').hidden = false;
    let job;
    do {
      await new Promise(done => setTimeout(done, 800)); job = await (await api('/api/jobs/' + encodeURIComponent(result.job_id))).json();
      $('progress').max = job.total || 100; $('progress').value = job.progress || 0; status(`正在生成 ${job.progress || 0} / ${job.total || '…'} 张。`);
    } while (job.status === 'running' || job.status === 'pending');
    if (job.status !== 'complete') throw new Error(job.error || '生成未完成。');
    const value = job.result || {}; status(`生成完成。\n${value.files ?? value.count ?? job.total ?? state.entries.length} 张图片已通过校验。\n${value.output_dir || value.path || outputDir}`);
  } finally { $('generate').disabled = false; }
});

let dialogMode = 'save';
for (const mode of ['save', 'load']) $(mode).onclick = () => { dialogMode = mode; $('dialog-title').textContent = mode === 'save' ? '保存日历配置' : '加载日历配置'; $('path-dialog').showModal(); };
$('path-dialog').addEventListener('close', () => {
  if ($('path-dialog').returnValue !== 'confirm') return;
  run(async () => {
    const path = $('config-path').value.trim();
    if (dialogMode === 'save') { const result = await (await api('/api/save-config', {config: config(), path})).json(); status('配置已保存：' + result.path); }
    else { const result = await (await api('/api/load-config', {path})).json(); applyConfig(result.config); state.photos = []; displayLibrary(); if (result.config.photo_dir) await scan(); await resolve(); }
  });
});

run(async () => {
  const defaults = await (await api('/api/defaults')).json(); state.token = defaults.token; state.testMode = Boolean(defaults.test_mode);
  const start = new Date(), end = new Date(start); end.setDate(end.getDate() + 6);
  applyConfig({...defaults, start_date: defaults.start_date || iso(start), end_date: defaults.end_date || iso(end), orientation: 'portrait', fit: 'auto', mapping_mode: defaults.mapping_mode || 'strict', photos_per_day: 1, hold_days: 1});
  $('output-dir').value = defaults.output_dir || '';
  if (defaults.photo_dir) await scan();
  if (defaults.photo_dir || Object.keys(state.dates).length) await resolve();
});
