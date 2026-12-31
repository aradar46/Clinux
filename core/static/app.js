/*
 * Clinux front end. Plain JavaScript, no dependencies.
 *
 * Buttons name an action with data-do, fields with data-change / data-input, forms with
 * data-submit, and "More" buttons name a menu with data-menu. data-arg is passed along.
 * All of them are looked up in ACTIONS and MENUS below.
 */
'use strict';

const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const icon = name => `<svg class="i" aria-hidden="true"><use href="#i-${name}"/></svg>`;
// A row's picture: the app's own icon when there is one, a drawn one otherwise.
const tile = (name, image = '') =>
  `<span class="tile">${icon(name)}${image ? `<img src="${esc(image)}" alt="" loading="lazy">` : ''}</span>`;
const iconUrl = path => (path ? `/api/icons/view?path=${encodeURIComponent(path)}` : '');
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

const S = {
  tab: '', home: '', options: null,
  procs: null, procSort: 'cpu',
  clean: null, cleanPicked: new Set(),
  apps: [], found: [], appPart: 'installed', app: null,
  skills: [], skillsRoot: '', aiPart: 'skills', groups: {}, aiStorage: null,
  dot: null, openPkgs: new Set(),
  ab: null,
};

// ---- Talking to the server --------------------------------------------------
async function api(path, body, method) {
  let res;
  try {
    res = await fetch('/api/' + path, body === undefined && !method ? {} : {
      method: method || 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
  } catch {
    throw new Error('Clinux is not running. Open it again.');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status}).`);
  return data;
}

// For calls that answer 200 with success: false.
async function must(...args) {
  const data = await api(...args);
  if (data.success === false) throw new Error(data.error || data.message || 'That did not work.');
  return data;
}

// ---- Small helpers ----------------------------------------------------------
function toast(text, bad = false) {
  const box = $('toasts');
  const el = document.createElement('div');
  el.textContent = text;
  if (bad) el.className = 'bad';
  box.append(el);
  while (box.children.length > 3) box.firstChild.remove();
  if (box.matches(':popover-open')) box.hidePopover();
  box.showPopover(); // shown last, so it sits above an open dialog
  setTimeout(() => { el.remove(); if (!box.children.length) box.hidePopover(); }, bad ? 8000 : 3500);
}

// Replace a list but keep keyboard focus on the same control.
function fill(id, html) {
  const box = $(id);
  const { do: d, change: c, menu: m, arg } = box.contains(document.activeElement) ? document.activeElement.dataset : {};
  box.innerHTML = html;
  if (d || c || m) {
    [...box.querySelectorAll('[data-arg]')]
      .find(el => el.dataset.arg === arg && el.dataset.do === d && el.dataset.change === c && el.dataset.menu === m)?.focus();
  }
}

// Row buttons are quiet by default; pass '' as cls for one that should stand out.
const btn = (label, action, arg, about = '', cls = 'quiet') =>
  `<button type="button" class="btn ${cls}" data-do="${action}" data-arg="${esc(arg)}" aria-label="${esc(`${label} ${about}`.trim())}">${label}</button>`;
const moreBtn = (menu, arg, about) =>
  `<button type="button" class="btn quiet" data-menu="${menu}" data-arg="${esc(arg)}" aria-label="${esc(`More for ${about}`)}">More</button>`;
const text = (name, sub = '', bad = false) =>
  `<div class="grow"><div class="name">${esc(name)}</div>${sub ? `<div class="sub ${bad ? 'bad' : ''}" title="${esc(sub)}">${esc(sub)}</div>` : ''}</div>`;
const row = (...parts) => `<div class="row">${parts.join('')}</div>`;
const empty = message => `<div class="empty">${esc(message)}</div>`;

function press(id, value) {
  for (const b of $(id).children) b.setAttribute('aria-pressed', b.dataset.arg === value);
}

function short(path) {
  const p = path || '';
  return S.home && (p === S.home || p.startsWith(S.home + '/')) ? '~' + p.slice(S.home.length) : p;
}

function size(bytes) {
  let n = bytes || 0, i = 0;
  while (n >= 1024 && i < 4) { n /= 1024; i++; }
  return `${i ? n.toFixed(1) : n} ${['B', 'KB', 'MB', 'GB', 'TB'][i]}`;
}

function ask(title, message, yes, danger = false) {
  $('askT').textContent = title;
  $('askText').textContent = message;
  $('askYes').textContent = yes;
  $('askYes').className = 'btn ' + (danger ? 'danger' : 'main');
  const dlg = $('askDlg');
  dlg.returnValue = 'no';
  dlg.showModal();
  return new Promise(done => dlg.addEventListener('close', () => done(dlg.returnValue === 'yes'), { once: true }));
}

function openForm(id) {
  const dlg = $(id);
  dlg.querySelector('[role=alert]').hidden = true;
  dlg.querySelectorAll('details').forEach(d => { d.open = false; });
  dlg.showModal();
}

function showOutput(title, result) {
  $('outT').textContent = title;
  $('outText').textContent =
    [result.command && `$ ${result.command}`, result.output, result.error].filter(Boolean).join('\n\n') || 'No output.';
  $('outDlg').showModal();
}

// ---- Pages ------------------------------------------------------------------
const PAGES = {
  dashboard: loadDashboard,
  cleaner: () => (S.clean ? renderCleaner() : scanCleaner()),
  apps: loadApps,
  ai: () => ACTIONS.aiPart(S.aiPart),
  dotfiles: loadDotfiles,
  agentblock: loadAgentblock,
  setup: loadSetup,
  options: renderSettings,
};

function visibleTabs() {
  return S.options.tabs.filter(t => t.visible && PAGES[t.id]);
}

function renderTabs() {
  $('tabs').innerHTML = visibleTabs().map(t => `<a href="#${t.id}" data-tab="${t.id}">${icon(t.id)}${esc(t.name)}</a>`).join('');
  for (const a of document.querySelectorAll('[data-tab]')) {
    if (a.dataset.tab === S.tab) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
}

function openPage() {
  const wanted = location.hash.slice(1);
  const first = S.options.behavior?.start_dashboard === false ? visibleTabs()[0]?.id : 'dashboard';
  S.tab = PAGES[wanted] ? wanted : first || 'dashboard';
  for (const el of document.querySelectorAll('main > section')) el.hidden = el.id !== 'view-' + S.tab;
  renderTabs();
  attempt(PAGES[S.tab]);
}

// ---- Dashboard --------------------------------------------------------------
async function loadDashboard() {
  renderSizes();
  const jobs = [
    api('stats/disk').then(({ disk }) => {
      $('diskFree').textContent = disk.free_formatted;
      $('diskUsed').textContent = `${disk.used_formatted} of ${disk.total_formatted} used`;
      $('diskBar').value = disk.usage_percent;
    }),
    loadProcesses(),
  ];
  if (!S.clean) jobs.push(scanCleaner());
  if (!S.aiStorage) jobs.push(loadAiStorage());
  await Promise.all(jobs);
}

function renderSizes() {
  if (S.clean) $('dashJunk').textContent = S.clean.total_size_formatted;
  if (S.aiStorage) $('dashAI').textContent = S.aiStorage.total_size_formatted;
}

async function loadProcesses() {
  S.procs = await api('system/processes');
  renderProcesses();
}

function renderProcesses() {
  press('procSort', S.procSort);
  const list = (S.procs?.[S.procSort === 'cpu' ? 'top_cpu' : 'top_mem'] || []).filter(p => p.command !== 'ps').slice(0, 10);
  $('procRows').innerHTML = list.map(p =>
    `<tr><td>${esc(p.command)}</td><td class="num note">${esc(p.pid)}</td><td class="num">${esc(p.cpu)}%</td><td class="num">${esc(p.rss)}</td></tr>`).join('');
}

// ---- Cleaner ----------------------------------------------------------------
async function scanCleaner() {
  $('cleanAllRow').hidden = true;
  $('cleanBtn').disabled = true;
  fill('cleanRows', empty('Scanning…'));
  try {
    S.clean = await api('cleaner/scan');
  } catch (e) {
    fill('cleanRows', empty('The scan failed.'));
    throw e;
  }
  S.clean.targets.sort((a, b) => b.size_bytes - a.size_bytes);
  S.cleanPicked = new Set(S.clean.targets.filter(t => t.default_checked && t.safe_to_clean).map(t => t.id));
  renderCleaner();
  renderSizes();
}

function renderCleaner() {
  const { targets, total_size_formatted: total } = S.clean;
  const picked = targets.filter(t => S.cleanPicked.has(t.id));
  $('cleanAllRow').hidden = !targets.length;
  $('cleanAll').checked = picked.length > 0 && picked.length === targets.length;
  $('cleanAll').indeterminate = picked.length > 0 && picked.length < targets.length;
  $('cleanTotal').textContent = `${total} found`;
  const biggest = targets[0]?.size_bytes || 1;
  $('cleanBtn').disabled = !picked.length;
  $('cleanBtn').textContent = picked.length ? `Clean ${size(picked.reduce((n, t) => n + t.size_bytes, 0))}` : 'Clean';
  fill('cleanRows', targets.map(t => `
    <label class="row" title="${esc(t.description)}">
      <input type="checkbox" data-change="cleanPick" data-arg="${esc(t.id)}" ${S.cleanPicked.has(t.id) ? 'checked' : ''}>
      ${text(t.name, short(t.path))}
      ${t.needs_sudo ? '<span class="note small">Needs admin</span>' : ''}
      <span class="share"><span style="width:${Math.max(1, t.size_bytes / biggest * 100)}%"></span></span>
      <span class="num size">${esc(t.size_formatted)}</span>
    </label>`).join('') || empty('Nothing to clean.'));
}

async function cleanPicked() {
  const picked = S.clean.targets.filter(t => S.cleanPicked.has(t.id));
  const mine = picked.filter(t => !t.needs_sudo);
  const admin = picked.filter(t => t.needs_sudo);
  if (mine.length) {
    const total = size(mine.reduce((n, t) => n + t.size_bytes, 0));
    if (!await ask(`Delete ${total}?`, `${mine.map(t => t.name).join(', ')}. This cannot be undone.`, 'Delete', true)) return;
    const done = await api('cleaner/clean', { targets: mine.map(t => t.id) });
    const failed = (done.results || []).filter(r => r.error || r.success === false);
    if (failed.length) toast(`Some items were not cleaned: ${failed.map(r => r.error || r.name || r.id).join('; ')}`, true);
    toast(`Freed ${done.freed_formatted}.`);
  }
  if (admin.length) {
    $('sudoText').textContent = `${admin.map(t => t.name).join(', ')} can only be cleaned by an administrator.`;
    $('sudoCmd').textContent = [...new Set(admin.map(t => t.sudo_command).filter(Boolean))].join(' && ');
    $('sudoDlg').showModal();
  }
  if (mine.length) await scanCleaner();
}

// ---- Portable apps ----------------------------------------------------------
async function loadApps() {
  renderApps();
  const [apps, found] = await Promise.all([api('apps'), api('discovered')]);
  S.apps = apps.apps || [];
  S.found = found.discovered || [];
  renderApps();
}

function renderApps() {
  const query = $('appSearch').value.trim().toLowerCase();
  const by = $('appSort').value;
  const lists = {
    installed: S.apps.filter(a => !a.ignored),
    found: S.found.filter(f => !f.ignored),
    ignored: [...S.apps, ...S.found].filter(x => x.ignored),
  };
  for (const b of $('appPart').children) {
    b.textContent = `${{ installed: 'Installed', found: 'Found', ignored: 'Ignored' }[b.dataset.arg]} ${lists[b.dataset.arg].length}`;
  }
  press('appPart', S.appPart);
  $('addAllBtn').hidden = S.appPart !== 'found' || lists.found.length < 2;

  const list = lists[S.appPart]
    .filter(a => `${a.display_name} ${a.name} ${a.description || ''}`.toLowerCase().includes(query))
    .sort((a, b) => (by === 'size' ? (b.size_bytes || 0) - (a.size_bytes || 0) : a.display_name.localeCompare(b.display_name)));
  const none = {
    installed: 'No apps yet. Install one from an archive, or add one you already have.',
    found: 'No other apps found on this computer.',
    ignored: 'Nothing ignored.',
  }[S.appPart];
  fill('appRows', list.map(a => {
    const isFound = S.found.includes(a);
    const about = [a.version && a.version !== '1.0.0' && `Version ${a.version}`, a.size_formatted, short(a.install_path || a.archive_path)].filter(Boolean).join(' · ');
    const broken = !isFound && a.status_color === 'red';
    const picture = isFound ? iconUrl(a.icon_path) : a.icon_path && `/api/apps/${a.id}/icon`;
    const label = tile('apps', picture) + text(a.display_name, broken ? a.status_message || 'Its files are missing.' : about, broken);
    if (a.ignored) return row(label, btn('Restore', isFound ? 'restoreFound' : 'restoreApp', isFound ? a.ignore_key : a.id, a.display_name));
    if (isFound) return row(label, btn('Add', 'addFound', a.ignore_key, a.display_name, ''), moreBtn('found', a.ignore_key, a.display_name));
    return row(label, btn('Open', 'launch', a.id, a.display_name, ''), moreBtn('app', a.id, a.display_name));
  }).join('') || empty(query ? 'No match.' : none));
}

const appById = id => S.apps.find(a => String(a.id) === id);
const foundByKey = key => S.found.find(f => f.ignore_key === key);
const slug = name => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

// ---- AI ---------------------------------------------------------------------
async function loadSkills() {
  const data = await api('ai/skills');
  S.skills = data.skills || [];
  S.skillsRoot = data.skills_root || '';
  renderSkills();
}

function renderSkills() {
  $('skillsRoot').textContent = short(S.skillsRoot);
  const query = $('skillSearch').value.trim().toLowerCase();
  const groups = new Map();
  for (const s of S.skills) {
    if (!`${s.name} ${s.category} ${s.description}`.toLowerCase().includes(query)) continue;
    const name = s.category || 'General';
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(s);
  }
  fill('skillGroups', [...groups].map(([name, list]) => {
    const all = S.skills.filter(s => (s.category || 'General') === name);
    const open = query || (S.groups[name] ?? S.skills.length <= 40);
    return `
      <details class="group panel" data-group="${esc(name)}" ${open ? 'open' : ''}>
        <summary>${esc(name)} <span class="count">${all.filter(s => s.active).length} of ${all.length} on</span></summary>
        ${query ? '' : `<div class="bar">${btn('Turn all on', 'skillGroup', `on:${name}`, name)}${btn('Turn all off', 'skillGroup', `off:${name}`, name)}</div>`}
        <div class="rows">${list.map(s => `
          <label class="row">
            <input type="checkbox" data-change="skill" data-arg="${esc(s.key)}" ${s.active ? 'checked' : ''}>
            ${text(s.display_name || s.name, s.description)}
          </label>`).join('')}</div>
      </details>`;
  }).join('') || empty(query ? 'No match.' : 'No skills in this folder.'));
}

async function loadAiStorage() {
  S.aiStorage = await api('ai/storage');
  const { models = [], workspaces = [] } = S.aiStorage;
  fill('modelRows', models.map(m =>
    row(tile('ai'), text(m.name, m.source), `<span class="num size">${esc(m.size_formatted)}</span>`, btn('Delete', 'deleteModel', m.id, m.name))).join('') || empty('No models found.'));
  fill('logRows', workspaces.map(w =>
    row(tile('chat'), text(w.name, w.description || short(w.path)), `<span class="num size">${esc(w.size_formatted)}</span>`, btn('Delete', 'deleteLogs', w.id, w.name))).join('') || empty('No logs found.'));
  renderSizes();
}

// ---- Dotfiles ---------------------------------------------------------------
async function loadDotfiles() {
  S.dot = await api('dotfiles/status');
  const { exists, repo_path: repo, git = {}, stow_installed: stow } = S.dot;
  $('dotRepo').textContent = short(repo);
  $('dotBody').hidden = !exists;
  $('dotMissing').hidden = exists;
  $('dotMissing').textContent = `The folder ${short(repo)} does not exist. Choose another one.`;
  if (!exists) return;

  const changed = (git.modified_files || 0) + (git.untracked_files || 0);
  $('syncPanel').hidden = !git.is_git;
  $('syncInfo').textContent = git.behind ? 'Your other machine has saved changes. Press Update.'
    : changed || git.ahead ? 'This machine has changes that are not saved yet.' : 'Everything is saved.';
  $('gitForm').hidden = !git.is_git;
  $('gitInit').hidden = !!git.is_git;
  $('gitInfo').textContent = !git.is_git ? 'This folder does not use Git yet.' : [
    git.branch || 'no branch',
    changed ? plural(changed, 'changed file') : 'no changes',
    git.ahead && `${git.ahead} to push`,
    git.behind && `${git.behind} to pull`,
  ].filter(Boolean).join(' · ');
  $('gitInfo').title = git.last_commit ? `Last commit: ${git.last_commit}` : '';
  $('noStow').hidden = !!stow;
  renderPackages();

  // Ask GitHub once per visit, so the Sync line knows about the other machine.
  if (git.is_git && S.checkedRepo !== repo) {
    S.checkedRepo = repo;
    $('syncInfo').textContent = 'Checking GitHub.';
    const checked = await api('dotfiles/git', { action: 'fetch' }).catch(() => ({}));
    await loadDotfiles();
    if (!checked.success) $('syncInfo').textContent = 'Could not reach GitHub.';
  }
}

function renderPackages() {
  const all = S.dot?.packages || [];
  const query = $('pkgSearch').value.trim().toLowerCase();
  const filter = $('pkgFilter').value;
  const list = all.filter(p => p.name.toLowerCase().includes(query)
    && (filter === 'all' || (filter === 'stowed') === (p.status === 'stowed')));
  $('pkgCount').textContent = `${all.filter(p => p.status === 'stowed').length} of ${all.length} stowed`;
  fill('pkgRows', list.map(p => {
    const on = p.status === 'stowed';
    const state = {
      stowed: `Stowed · ${plural(p.total_files, 'file')}`,
      partial: `Only ${p.stowed_files} of ${p.total_files} files stowed`,
      empty: 'Empty',
    }[p.status] || `Not stowed · ${plural(p.total_files, 'file')}`;
    const files = S.openPkgs.has(p.name)
      ? `<div class="files">${(p.files || []).map(f => `<div>${esc(f.path)}${f.stowed ? '' : ' <span class="warn">not stowed</span>'}</div>`).join('')}</div>` : '';
    return row(
      tile('package'),
      `<div class="grow"><div class="name">${esc(p.name)}</div><div class="sub ${{ stowed: 'good', partial: 'warn' }[p.status] || ''}">${esc(state)}</div></div>`,
      btn(on ? 'Unstow' : 'Stow', 'stow', `${on ? 'unstow' : 'stow'}:${p.name}`, p.name, on ? 'quiet' : ''),
      moreBtn('pkg', p.name, p.name)) + files;
  }).join('') || empty(all.length ? 'No match.' : 'No packages yet. Each folder in here, such as "zsh", becomes one.'));
}

async function stow(arg) {
  const [verb, name] = [arg.slice(0, arg.indexOf(':')), arg.slice(arg.indexOf(':') + 1)];
  const what = name === '__all__' ? 'all packages' : name;
  if (verb === 'adopt' && !await ask(`Adopt files into ${what}?`,
    'Files already in your home folder replace the copies in your dotfiles folder.', 'Adopt')) return;
  if (verb === 'unstow' && name === '__all__' && !await ask('Unstow all packages?',
    'This removes every link from your home folder. Your dotfiles folder is not changed.', 'Unstow all', true)) return;
  const result = await api('dotfiles/stow', {
    action: { test: 'stow', adopt: 'stow' }[verb] || verb,
    package: name,
    simulate: verb === 'test',
    adopt: verb === 'adopt',
    no_folding: $('noFolding').checked,
    dotfiles_flag: $('dotPrefix').checked,
  });
  const label = { stow: 'Stowed', unstow: 'Unstowed', restow: 'Restowed', adopt: 'Adopted' }[verb];
  if (verb === 'test' || !result.success) showOutput(result.success ? `Test: ${what}` : `Could not finish: ${what}`, result);
  else toast(`${label} ${what}.`);
  if (verb !== 'test') await loadDotfiles();
}

async function sync(command) {
  if (command === 'update' && !await ask('Update this machine?',
    'Your GNOME look, extensions, skills and settings will match the last save. GNOME changes you have not saved on this machine are replaced.', 'Update')) return;
  await runSync(command);
}

async function runSync(command, force = false) {
  const buttons = document.querySelectorAll('[data-do="sync"]');
  buttons.forEach(b => { b.disabled = true; });
  $('syncInfo').textContent = command === 'save' ? 'Saving. This can take a minute.' : 'Updating. This can take a minute.';
  try {
    const result = await api('dotfiles/run', { command, force });
    if (!result.success) showOutput(command === 'save' ? 'Could not save' : 'Could not update', result);
    else if (command === 'update' && result.output) showOutput('Updated', result);
    else toast(command === 'save' ? 'Saved. Now press Update on your other machine.' : 'Updated.');
  } finally {
    buttons.forEach(b => { b.disabled = false; });
    await loadDotfiles();
  }
}

async function git(action) {
  const message = $('commitMsg').value.trim();
  if (action.startsWith('commit') && !message) {
    $('commitMsg').focus();
    throw new Error('Write what changed first.');
  }
  const result = await api('dotfiles/git', { action, message });
  const reading = ['diff', 'status', 'log', 'fetch'].includes(action);
  if (reading || !result.success) showOutput(result.success ? `Git ${action}` : 'Git reported a problem', result);
  else toast({ commit: 'Committed.', commit_push: 'Committed and pushed.', push: 'Pushed.', init: 'Git is set up.' }[action] || 'Up to date.');
  if (result.success && action.startsWith('commit')) $('commitMsg').value = '';
  await loadDotfiles();
}

// ---- AgentBlock -------------------------------------------------------------
const abLabel = a => `${a.name} (${a.id})`;

async function loadAgentblock() {
  S.ab = await api('agentblock/status');
  const { firejail, folders, apps, cmds, available_apps: available, running, claude } = S.ab;
  $('abMissing').hidden = firejail;
  $('abFoldersN').textContent = folders.length;
  $('abAppsN').textContent = apps.length;
  $('abCmdsN').textContent = cmds.length;
  fill('abFolders', folders.map(f => row(
    tile('folder'), text(short(f.path), f.exists ? '' : 'This folder no longer exists.', true),
    btn('Test', 'abTest', f.path, f.path), btn('Change', 'abChange', f.path, f.path), btn('Remove', 'abRemove', `folder:${f.path}`, f.path))).join('') || empty('No folders hidden yet.'));
  fill('abApps', apps.map(a => row(tile('apps', iconUrl(a.icon_path)), text(a.name, a.problem, true), btn('Remove', 'abRemove', `app:${a.id}`, a.name))).join('') || empty('No apps protected yet.'));
  fill('abCmds', cmds.map(c => row(tile('terminal'), text(c), btn('Remove', 'abRemove', `cmd:${c}`, c))).join('') || empty('No commands protected yet.'));
  $('abAppList').innerHTML = available.map(a => `<option value="${esc(abLabel(a))}"></option>`).join('');
  $('abClaudeRow').hidden = !claude.available;
  $('abClaude').checked = claude.on;
  $('abClaudeProblem').textContent = claude.problem;
  $('abRunning').hidden = !running;
  $('abRunning').querySelector('pre').textContent = running;
}

async function agentblock(action, value, old = '') {
  const result = await must('agentblock/action', { action, value, old, key: localStorage.getItem('clinux_agentblock_key') || '' });
  toast(result.message);
  await loadAgentblock();
}

// ---- Setup ------------------------------------------------------------------
async function loadSetup() {
  S.setup = await api('setup');
  const missing = S.setup.tools.filter(t => !t.installed);
  const done = S.setup.tools.filter(t => t.installed);
  const line = t => tile(t.page === 'AgentBlock' ? 'agentblock' : t.page === 'Dotfiles' ? 'dotfiles' : 'package') + text(t.name, `${t.page}: ${t.why}`);
  $('setupMissingN').textContent = missing.length;
  $('setupDoneN').textContent = done.length;
  fill('setupMissing', missing.map(t => row(line(t),
    t.install ? btn('Copy command', 'copyInstall', t.install, t.name) : `<span class="note">Package: ${esc(t.package)}</span>`)).join('')
    || empty('Nothing. Every tool Clinux uses is installed.'));
  fill('setupDone', done.map(t => row(line(t), '<span class="good">Installed</span>')).join('') || empty('Nothing yet.'));
  $('setupAll').hidden = !S.setup.install_all;
  $('setupCommand').textContent = S.setup.install_all;
  $('setupUnknown').hidden = !missing.length || !!S.setup.install_all;
}

// ---- Settings ---------------------------------------------------------------
function applyTheme() {
  const theme = S.options.appearance?.theme;
  if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

function renderSettings() {
  const theme = S.options.appearance?.theme;
  $('theme').value = theme === 'light' || theme === 'dark' ? theme : 'system';
  $('startDashboard').checked = S.options.behavior?.start_dashboard !== false;
  const tabs = S.options.tabs.filter(t => PAGES[t.id]);
  fill('tabRows', tabs.map((t, i) => row(
    `<label class="check grow"><input type="checkbox" data-change="tabShow" data-arg="${esc(t.id)}" ${t.visible ? 'checked' : ''}> ${esc(t.name)}</label>`,
    i > 0 ? btn('Up', 'tabUp', t.id, t.name) : '')).join(''));
}

async function saveSettings() {
  S.options.appearance = { theme: $('theme').value };
  S.options.behavior = { ...S.options.behavior, start_dashboard: $('startDashboard').checked };
  S.options = (await must('options', { options: S.options })).options;
  applyTheme();
  renderTabs();
  renderSettings();
}

// ---- File picker ------------------------------------------------------------
const P = { mode: 'all', data: null, selected: '', result: null };

// Opens the picker. Resolves with a path, or null when cancelled.
async function pick(mode, start) {
  Object.assign(P, { mode, selected: '', result: null });
  $('pickT').textContent = { dir: 'Choose a folder', archive: 'Choose an archive' }[mode] || 'Choose a file';
  $('pickBtn').textContent = mode === 'dir' ? 'Use this folder' : 'Choose';
  await browse(start || (mode === 'archive' ? '~/Downloads' : '~'));
  $('picker').showModal();
  return new Promise(done => $('picker').addEventListener('close', () => done(P.result), { once: true }));
}

async function browse(path) {
  P.data = await api(`browse?path=${encodeURIComponent(path)}&mode=${P.mode}&show_hidden=${$('pickHidden').checked ? 1 : 0}`);
  P.selected = '';
  $('pickFilter').value = '';
  $('pickPlaces').innerHTML = P.data.quick_links.map(q =>
    `<button type="button" data-do="pickOpen" data-arg="${esc(q.path)}">${esc(q.name)}</button>`).join('');

  let at = '';
  const { current_path: here, home_path: home } = P.data;
  const inHome = here === home || here.startsWith(home + '/');
  const crumbs = [[inHome ? 'Home' : '/', inHome ? home : '/']];
  at = inHome ? home : '';
  for (const part of here.slice(at.length).split('/').filter(Boolean)) crumbs.push([part, at += '/' + part]);
  $('pickCrumbs').innerHTML = (inHome ? '<button type="button" data-do="pickOpen" data-arg="/">/</button>' : '')
    + crumbs.map(([name, p]) => `<button type="button" data-do="pickOpen" data-arg="${esc(p)}">${esc(name)}</button>`).join('<span>›</span>');
  renderPicker();
  $('pickEntries').scrollTop = 0;
}

function pickerList() {
  const query = $('pickFilter').value.trim().toLowerCase();
  return P.data.items.filter(i => i.name.toLowerCase().includes(query));
}

function renderPicker() {
  const none = $('pickFilter').value ? 'No match.' : { dir: 'No folders inside.', archive: 'No archives here.' }[P.mode] || 'Nothing here.';
  fill('pickEntries', pickerList().map(i => `
    <button type="button" data-do="${i.is_dir ? 'pickOpen' : 'pickFile'}" data-arg="${esc(i.path)}" ${i.is_dir ? '' : `aria-pressed="${i.path === P.selected}"`}>
      ${icon(i.is_dir ? 'folder' : 'file')}<span class="grow">${esc(i.name)}</span><span class="num">${esc(i.size_formatted)}</span>
    </button>`).join('') || empty(none));
  $('pickBtn').disabled = P.mode !== 'dir' && !P.selected;
}

function choose(path) {
  P.result = path;
  $('picker').close();
}

// ---- Menus behind "More" ----------------------------------------------------
// Each item is [label, action, argument, dangerous?]; null draws a line.
const MENUS = {
  app: id => [
    ['Open folder', 'openFolder', id],
    ['Update', 'openUpdate', id],
    ['Edit', 'openEdit', id],
    null,
    ['Remove', 'openRemove', id, true],
  ],
  found: key => [['Check details, then add', 'reviewFound', key], ['Ignore', 'ignoreFound', key]],
  git: () => [
    ['Check for changes', 'git', 'fetch'],
    ['Show changes', 'git', 'diff'],
    ['Status', 'git', 'status'],
    ['History', 'git', 'log'],
    null,
    ['Save GNOME settings here', 'gnome', 'gnome-out'],
    ['Load GNOME settings', 'gnome', 'gnome-in'],
    null,
    ['Start over from GitHub', 'startOver', '', true],
  ],
  stowAll: () => [
    ['Test all (changes nothing)', 'stow', 'test:__all__'],
    ['Restow all', 'stow', 'restow:__all__'],
    ['Adopt existing files', 'stow', 'adopt:__all__'],
    null,
    ['Unstow all', 'stow', 'unstow:__all__', true],
  ],
  pkg: name => [
    [S.openPkgs.has(name) ? 'Hide files' : 'Show files', 'pkgFiles', name],
    ['Test (changes nothing)', 'stow', `test:${name}`],
    ['Restow', 'stow', `restow:${name}`],
    ['Adopt existing files', 'stow', `adopt:${name}`],
    // A partly stowed package offers Stow on its row, so Unstow lives here.
    ...(S.dot.packages.find(p => p.name === name)?.status === 'partial' ? [['Unstow', 'stow', `unstow:${name}`]] : []),
  ],
};

let menuClosed = { from: null, at: 0 };

function openMenu(from) {
  if (menuClosed.from === from && Date.now() - menuClosed.at < 250) return; // this click just closed it
  const menu = $('menu');
  menu.innerHTML = MENUS[from.dataset.menu](from.dataset.arg).map(item => (item
    ? `<button type="button" data-do="${item[1]}" data-arg="${esc(item[2])}" class="${item[3] ? 'bad' : ''}">${esc(item[0])}</button>` : '<hr>')).join('');
  menu.from = from;
  menu.showPopover();
  const at = from.getBoundingClientRect();
  const fits = at.bottom + 4 + menu.offsetHeight < innerHeight;
  menu.style.top = `${Math.max(8, fits ? at.bottom + 4 : at.top - 4 - menu.offsetHeight)}px`;
  menu.style.left = `${Math.max(8, at.right - menu.offsetWidth)}px`;
  menu.querySelector('button').focus();
}

// ---- Everything a control can do --------------------------------------------
const ACTIONS = {
  close: (_, el) => el.closest('dialog').close(),

  // Dashboard
  procSort: by => { S.procSort = by; renderProcesses(); },

  // Cleaner
  rescan: scanCleaner,
  clean: cleanPicked,
  cleanPick: (id, el) => { S.cleanPicked[el.checked ? 'add' : 'delete'](id); renderCleaner(); },
  cleanAll: (_, el) => {
    S.cleanPicked = new Set(el.checked ? S.clean.targets.filter(t => t.safe_to_clean).map(t => t.id) : []);
    renderCleaner();
  },
  copySudo: async () => { await navigator.clipboard.writeText($('sudoCmd').textContent); toast('Copied.'); },
  sudoDone: async () => { $('sudoDlg').close(); await scanCleaner(); },

  // Portable apps
  renderApps,
  appPart: part => { S.appPart = part; renderApps(); },
  launch: async id => { await must(`apps/${id}/launch`, {}); toast(`Opening ${appById(id).display_name}.`); },
  openFolder: id => must(`apps/${id}/open-folder`, {}),
  restoreApp: async id => { await must(`apps/${id}/edit`, { ignored: false }); await loadApps(); },
  restoreFound: async key => { await must('discovered/unignore', { key }); await loadApps(); },
  ignoreFound: async key => {
    await must('discovered/ignore', { key, display_name: foundByKey(key).display_name });
    await loadApps();
  },
  addFound: async key => {
    const { app } = await must('discovered/add', foundByKey(key));
    toast(`Added ${app.display_name}.`);
    await loadApps();
  },
  addAllFound: async () => {
    const list = S.found.filter(f => !f.ignored);
    if (!await ask(`Add ${plural(list.length, 'app')}?`, list.map(f => f.display_name).join(', '), 'Add all')) return;
    const failed = [];
    for (const f of list) await must('discovered/add', f).catch(e => failed.push(`${f.display_name}: ${e.message}`));
    if (failed.length) toast(`Not added: ${failed.join('; ')}`, true);
    if (failed.length < list.length) toast(`Added ${plural(list.length - failed.length, 'app')}.`);
    await loadApps();
  },
  reviewFound: async key => {
    const f = foundByKey(key);
    if (f.is_tarball_archive && f.archive_path) {
      ACTIONS.openInstall();
      $('inArchive').value = f.archive_path;
      await ACTIONS.inspect();
      return;
    }
    ACTIONS.openAdd();
    $('adDir').value = f.install_path;
    fillAdd(f);
  },

  openInstall: () => {
    $('installDlg').querySelector('form').reset();
    $('inInfo').hidden = true;
    openForm('installDlg');
  },
  inspect: async () => {
    const path = $('inArchive').value.trim();
    $('inInfo').hidden = !path;
    if (!path) return;
    $('inInfo').textContent = 'Reading the archive…';
    try {
      const a = await api('apps/inspect', { archive_path: path });
      if ($('inArchive').value.trim() !== path) return; // another archive was chosen meanwhile
      $('inInfo').textContent = `${size(a.archive_size_bytes)} · ${plural(a.total_files, 'file')} · ${plural(a.executables.length, 'program')} found`;
      $('inName').value = a.guessed_display_name || '';
      $('inSlug').value = a.guessed_name || '';
      $('inVersion').value = a.guessed_version || '';
      $('inDest').value = a.default_install_path || '';
    } catch (e) {
      $('inInfo').textContent = e.message;
    }
  },
  install: async () => {
    const { app } = await must('apps/install', {
      archive_path: $('inArchive').value.trim(),
      name: $('inSlug').value.trim() || slug($('inName').value),
      display_name: $('inName').value.trim(),
      version: $('inVersion').value.trim() || '1.0.0',
      description: $('inDesc').value.trim(),
      category: 'Utility',
      install_path: $('inDest').value.trim(),
      create_desktop: $('inMenu').checked,
      create_bin_symlink: $('inCmd').checked,
      flatten_wrapper: $('inFlatten').checked,
      terminal: $('inTerminal').checked,
    });
    $('installDlg').close();
    toast(`Installed ${app.display_name}.`);
    S.appPart = 'installed';
    await loadApps();
  },

  openAdd: () => { $('addDlg').querySelector('form').reset(); openForm('addDlg'); },
  detect: async () => {
    const path = $('adDir').value.trim();
    if (!path) return;
    const found = await api('apps/auto-resolve', { path });
    if (found.error) throw new Error(found.error);
    if ($('adDir').value.trim() === path) fillAdd(found);
  },
  add: async () => {
    const { app } = await must('apps/register', {
      name: $('adSlug').value.trim() || slug($('adName').value),
      display_name: $('adName').value.trim(),
      install_path: $('adDir').value.trim(),
      executable_path: $('adExec').value.trim(),
      version: $('adVersion').value.trim() || '1.0.0',
      description: $('adDesc').value.trim(),
      category: 'Utility',
      icon_path: $('adIcon').value.trim(),
      create_desktop: $('adMenu').checked,
      create_bin_symlink: $('adCmd').checked,
    });
    $('addDlg').close();
    toast(`Added ${app.display_name}.`);
    S.appPart = 'installed';
    await loadApps();
  },

  openUpdate: id => {
    S.app = appById(id);
    $('updateDlg').querySelector('form').reset();
    $('updateT').textContent = `Update ${S.app.display_name} ${S.app.version || ''}`;
    $('upSudo').hidden = !S.app.needs_sudo;
    openForm('updateDlg');
  },
  guessVersion: () => {
    const found = $('upArchive').value.match(/[-_.]v?(\d+(\.\d+)+)/);
    if (found) $('upVersion').value = found[1];
  },
  updateApp: async () => {
    const { app } = await must(`apps/${S.app.id}/update`, {
      archive_path: $('upArchive').value.trim(),
      version: $('upVersion').value.trim() || null,
      flatten_wrapper: $('upFlatten').checked,
    });
    $('updateDlg').close();
    toast(`Updated ${app.display_name}.`);
    await loadApps();
  },

  openEdit: id => {
    const a = S.app = appById(id);
    $('edName').value = a.display_name;
    $('edVersion').value = a.version || '';
    $('edExec').value = a.executable_path || '';
    $('edIcon').value = a.icon_path || '';
    $('edNotes').value = a.notes || '';
    $('edMenu').checked = !!a.desktop_entry_path;
    $('edCmd').checked = !!a.symlink_path;
    $('edTerminal').checked = !!a.terminal;
    openForm('editDlg');
  },
  editApp: async () => {
    const a = S.app;
    await must(`apps/${a.id}/edit`, {
      display_name: $('edName').value.trim(),
      version: $('edVersion').value.trim(),
      executable_path: $('edExec').value.trim(),
      icon_path: $('edIcon').value.trim(),
      terminal: $('edTerminal').checked,
      notes: $('edNotes').value.trim(),
    });
    if ($('edMenu').checked !== !!a.desktop_entry_path) await must(`apps/${a.id}/toggle-shortcut`, { type: 'desktop', enable: $('edMenu').checked });
    if ($('edCmd').checked !== !!a.symlink_path) await must(`apps/${a.id}/toggle-shortcut`, { type: 'symlink', enable: $('edCmd').checked });
    $('editDlg').close();
    toast('Saved.');
    await loadApps();
  },

  openRemove: id => {
    const a = S.app = appById(id);
    $('removeDlg').querySelector('form').reset();
    $('removeT').textContent = `Remove ${a.display_name}?`;
    $('rmFilesText').textContent = `Delete ${short(a.install_path)} (${a.size_formatted})`;
    $('rmSudo').hidden = !a.needs_sudo;
    openForm('removeDlg');
  },
  removeApp: async () => {
    const query = `delete_files=${$('rmFiles').checked}&delete_desktop=${$('rmMenu').checked}&delete_symlink=${$('rmCmd').checked}`;
    await must(`apps/${S.app.id}?${query}`, undefined, 'DELETE');
    $('removeDlg').close();
    toast(`Removed ${S.app.display_name}.`);
    await loadApps();
  },

  // AI
  aiPart: async part => {
    S.aiPart = part;
    press('aiPart', part);
    $('aiSkills').hidden = part !== 'skills';
    $('aiStorage').hidden = part !== 'storage';
    await (part === 'skills' ? loadSkills() : loadAiStorage());
  },
  renderSkills,
  skill: async (key, el) => {
    try {
      await must('ai/skills/toggle', { key, active: el.checked });
    } finally {
      await loadSkills();
    }
  },
  skillGroup: async arg => {
    const on = arg.startsWith('on:');
    await must('ai/skills/toggle', { category: arg.slice(arg.indexOf(':') + 1), active: on });
    await loadSkills();
  },
  skillsFolder: async () => {
    const path = await pick('dir', S.skillsRoot);
    if (!path) return;
    await must('ai/skills/source', { skills_root: path });
    await loadSkills();
  },
  deleteModel: async id => {
    const m = S.aiStorage.models.find(x => x.id === id);
    if (!await ask(`Delete ${m.name}?`, `This frees ${m.size_formatted}.`, 'Delete', true)) return;
    await must('ai/storage/delete', { model_id: id });
    toast(`Deleted ${m.name}.`);
    await loadAiStorage();
  },
  deleteLogs: async id => {
    const w = S.aiStorage.workspaces.find(x => x.id === id);
    if (!await ask(`Delete ${w.name}?`, `${w.description || ''} This frees ${w.size_formatted} and cannot be undone.`.trim(), 'Delete', true)) return;
    await must('ai/storage/clean', { workspace_id: id });
    toast(`Deleted ${w.name}.`);
    await loadAiStorage();
  },

  // Dotfiles
  renderPackages,
  stow,
  git,
  sync,
  startOver: async () => {
    if (!S.dot.has_script) throw new Error('This needs a "dotfiles" script in your folder, because it makes a backup first.');
    if (await ask('Start over from GitHub?', 'This machine will match GitHub exactly. Its own changes are kept in a backup branch.', 'Start over', true)) await runSync('update', true);
  },
  commitPush: () => git('commit'),
  pkgFiles: name => { S.openPkgs[S.openPkgs.has(name) ? 'delete' : 'add'](name); renderPackages(); },
  gnome: async command => {
    if (command === 'gnome-in' && !await ask('Load GNOME settings?', 'This replaces your current GNOME settings with the saved ones.', 'Load')) return;
    const result = await api('dotfiles/run', { command });
    if (result.success) toast(command === 'gnome-in' ? 'GNOME settings loaded.' : 'GNOME settings saved.');
    else showOutput('GNOME settings: something went wrong', result);
    await loadDotfiles();
  },
  dotFolder: async () => {
    const path = await pick('dir', S.dot?.exists ? S.dot.repo_path : '~');
    if (!path) return;
    await must('dotfiles/config', { repo_path: path, persist: true });
    await loadDotfiles();
  },

  // AgentBlock
  abFolder: async () => { const path = await pick('dir'); if (path) await agentblock('add_folder', path); },
  abChange: async old => { const path = await pick('dir', old); if (path) await agentblock('change_folder', path, old); },
  abTest: path => agentblock('test_folder', path),
  abRemove: arg => agentblock(`remove_${arg.slice(0, arg.indexOf(':'))}`, arg.slice(arg.indexOf(':') + 1)),
  abClaude: async (_, el) => {
    try {
      await agentblock('set_claude', el.checked ? 'on' : 'off');
    } catch (e) {
      el.checked = !el.checked;
      throw e;
    }
  },
  abApp: async () => {
    const typed = $('abAppInput').value.trim().toLowerCase();
    const found = S.ab.available_apps.filter(a => [abLabel(a), a.name, a.id].some(s => s.toLowerCase() === typed));
    if (found.length !== 1) throw new Error('Pick one app from the list.');
    await agentblock('add_app', found[0].id);
    $('abAppInput').value = '';
  },
  abCmd: async () => { await agentblock('add_cmd', $('abCmdInput').value); $('abCmdInput').value = ''; },

  // Setup
  setupCheck: async () => {
    await loadSetup();
    const left = S.setup.tools.filter(t => !t.installed).length;
    toast(left ? `${plural(left, 'tool')} still missing.` : 'Everything is installed.');
  },
  copyInstall: async command => {
    await navigator.clipboard.writeText(command || S.setup.install_all);
    toast('Copied. Paste it in a terminal, then come back here.');
  },

  // Settings
  saveSettings,
  tabShow: (id, el) => { S.options.tabs.find(t => t.id === id).visible = el.checked; return saveSettings(); },
  tabUp: id => {
    const tabs = S.options.tabs;
    const i = tabs.findIndex(t => t.id === id);
    [tabs[i - 1], tabs[i]] = [tabs[i], tabs[i - 1]];
    return saveSettings();
  },
  resetSettings: async () => {
    if (!await ask('Reset settings?', 'Theme, menu and folder choices go back to how they were at first.', 'Reset')) return;
    S.options = (await must('options', { action: 'reset' })).options;
    applyTheme();
    renderTabs();
    renderSettings();
  },
  update: async () => {
    toast('Updating…');
    const result = await api('self-update', {});
    if (!result.success) return showOutput('The update failed', result);
    if (!result.changed) return toast('You already have the newest version.');
    if (!result.restarting) return toast('Updated. Quit and open Clinux again to use the new version.');
    toast('Updated. Restarting…');
    for (let i = 0; i < 60; i++) {
      await new Promise(done => setTimeout(done, 250));
      const info = await fetch('/api/system-info').then(r => r.json()).catch(() => null);
      if (info && info.build !== S.build) return location.reload();
    }
    toast('Clinux did not come back. Open it again from the app menu.', true);
  },
  quit: async () => {
    if (!await ask('Quit Clinux?', 'You can close this tab afterwards.', 'Quit')) return;
    await api('shutdown', { quit: true });
    clearInterval(heartbeat);
    clearInterval(refresher);
    document.body.innerHTML = '<main><p class="empty">Clinux is closed. You can close this tab.</p></main>';
  },

  // File picker
  browse: async arg => {
    const [id, mode, near] = arg.split(':');
    const path = await pick(mode, $(id).value.trim() || (near && $(near).value.trim()));
    if (!path) return;
    $(id).value = path;
    $(id).dispatchEvent(new Event('change', { bubbles: true }));
  },
  pickOpen: async path => {
    await browse(path);
    if (!$('picker').contains(document.activeElement)) $('pickEntries').querySelector('button')?.focus();
  },
  pickFile: path => { P.selected = path; renderPicker(); },
  pickHidden: () => browse(P.data.current_path),
  pickChoose: () => choose(P.mode === 'dir' ? P.data.current_path : P.selected),
  renderPicker,
};

function fillAdd(f) {
  if (f.display_name) $('adName').value = f.display_name;
  if (f.name) $('adSlug').value = f.name;
  if (f.version) $('adVersion').value = f.version;
  if (f.executable_path) $('adExec').value = f.executable_path;
  if (f.icon_path) $('adIcon').value = f.icon_path;
  if (f.description) $('adDesc').value = f.description;
}

// ---- Wiring -----------------------------------------------------------------
async function attempt(work) {
  try {
    await work();
  } catch (e) {
    toast(e.message, true);
  }
}

const busy = new WeakSet();

// Runs an action once at a time per control, and shows its error where the user is looking.
async function run(name, arg, el) {
  if (busy.has(el)) return;
  busy.add(el);
  const slow = setTimeout(() => el.setAttribute('aria-busy', 'true'), 150);
  const alert = el.matches('form') && el.querySelector('[role=alert]');
  if (alert) alert.hidden = true;
  try {
    await ACTIONS[name](arg, el);
  } catch (e) {
    if (alert && el.closest('dialog').open) { alert.textContent = e.message; alert.hidden = false; }
    else toast(e.message, true);
  } finally {
    clearTimeout(slow);
    el.removeAttribute('aria-busy');
    busy.delete(el);
  }
}

document.addEventListener('click', e => {
  if (e.target.matches('dialog')) { e.target.close(); return; } // the dark area around it
  const menu = e.target.closest('[data-menu]');
  if (menu) { openMenu(menu); return; }
  const el = e.target.closest('[data-do]');
  if (!el) return;
  if (el.closest('#menu')) $('menu').hidePopover();
  run(el.dataset.do, el.dataset.arg, el);
});
document.addEventListener('change', e => { if (e.target.dataset.change) run(e.target.dataset.change, e.target.dataset.arg, e.target); });
document.addEventListener('input', e => { if (e.target.dataset.input) ACTIONS[e.target.dataset.input](); });
document.addEventListener('submit', e => {
  if (!e.target.dataset.submit) return;
  e.preventDefault();
  run(e.target.dataset.submit, undefined, e.target);
});
// An icon that cannot be loaded gives way to the drawn one behind it.
document.addEventListener('error', e => { if (e.target.matches?.('.tile img')) e.target.remove(); }, true);
document.addEventListener('toggle', e => {
  if (e.target.dataset?.group && !$('skillSearch').value) S.groups[e.target.dataset.group] = e.target.open;
}, true);

$('menu').addEventListener('beforetoggle', e => {
  if (e.newState === 'closed') menuClosed = { from: $('menu').from, at: Date.now() };
});
$('menu').addEventListener('keydown', e => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const items = [...$('menu').querySelectorAll('button')];
  items[(items.indexOf(document.activeElement) + step + items.length) % items.length].focus();
});
$('pickEntries').addEventListener('dblclick', e => {
  const el = e.target.closest('[data-do=pickFile]');
  if (el) choose(el.dataset.arg);
});
$('pickFilter').addEventListener('keydown', e => {
  if (e.key !== 'Enter') return;
  e.preventDefault(); // Enter opens the first match instead of choosing the current folder
  const first = pickerList()[0];
  if (first && $('pickFilter').value) run(first.is_dir ? 'pickOpen' : 'pickFile', first.path, $('pickFilter'));
});

// ---- Start ------------------------------------------------------------------
// Clinux opens this page with a key that allows AgentBlock changes. Keep it for other tabs.
const key = location.hash.match(/^#key=([\w-]+)$/);
if (key) {
  localStorage.setItem('clinux_agentblock_key', key[1]);
  history.replaceState(null, '', location.pathname);
}

// The server stops by itself soon after the last tab says goodbye.
const client = JSON.stringify({ client_id: 'client_' + Math.random().toString(36).slice(2, 10) });
const ping = () => fetch('/api/heartbeat', { method: 'POST', body: client }).catch(() => {});
ping();
const heartbeat = setInterval(ping, 3000);
const refresher = setInterval(() => { if (S.tab === 'dashboard' && !document.hidden) loadProcesses().catch(() => {}); }, 5000);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  ping();
  if (S.tab === 'setup') attempt(loadSetup); // back from the terminal
});
window.addEventListener('pagehide', () => navigator.sendBeacon('/api/shutdown', client));

attempt(async () => {
  const [info, options] = await Promise.all([api('system-info'), api('options')]);
  S.home = info.home;
  S.build = info.build;
  S.options = options.options;
  applyTheme();
  // The first time, start on Setup if a tool is missing.
  if (!location.hash && !localStorage.getItem('clinux_setup_seen')) {
    localStorage.setItem('clinux_setup_seen', '1');
    if ((await api('setup')).tools.some(t => !t.installed)) history.replaceState(null, '', '#setup');
  }
  window.addEventListener('hashchange', openPage);
  openPage();
});
