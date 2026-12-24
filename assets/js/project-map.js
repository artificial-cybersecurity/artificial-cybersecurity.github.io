/* Project map: filters, sorting, and the task panel. Data is embedded by the build script. */
(function () {
  var data = JSON.parse(document.getElementById('pm-data').textContent);
  var root = document.querySelector('.pm');
  var panel = document.getElementById('pm-panel');
  var body = root.querySelector('tbody');
  var all = function (sel) { return Array.from(root.querySelectorAll(sel)); };
  var tasks = {}, unlocks = {};
  var filters = { status: new Set(), priority: new Set(), owner: new Set(), late: new Set(), package: new Set() };
  var selected = null, opener = null;

  // Lateness depends on today's date, so it is worked out here and not in the build.
  var now = new Date();
  var today = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'), String(now.getDate()).padStart(2, '0')].join('-');
  data.tasks.forEach(function (t) {
    tasks[t.id] = t;
    t.late = t.status !== 'done' && t.due < today ? 'yes' : 'no';
    t.needs.forEach(function (n) { (unlocks[n] = unlocks[n] || []).push(t.id); });
  });
  all('[data-t]').forEach(function (el) { el.classList.toggle('late', tasks[el.dataset.t].late === 'yes'); });
  var lateCount = data.tasks.filter(function (t) { return t.late === 'yes'; }).length;
  if (lateCount) {
    var li = document.getElementById('pm-late');
    li.innerHTML = '<b>' + lateCount + '</b> late';
    li.hidden = false;
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
  }

  function matches(t) {
    return Object.keys(filters).every(function (f) { return !filters[f].size || filters[f].has(t[f]); });
  }

  function applyFilters() {
    var shown = data.tasks.filter(matches).length;
    var active = Object.keys(filters).some(function (f) { return filters[f].size; });
    all('.chip').forEach(function (c) { c.classList.toggle('dim', !matches(tasks[c.dataset.t])); });
    all('tbody tr').forEach(function (r) { r.hidden = !matches(tasks[r.dataset.t]); });
    all('.fb').forEach(function (b) { b.setAttribute('aria-pressed', filters[b.dataset.f].has(b.dataset.v)); });
    all('.box').forEach(function (b) { b.setAttribute('aria-pressed', filters.package.has(b.dataset.p)); });
    document.getElementById('pm-count').textContent = active ? shown + ' of ' + data.tasks.length + ' tasks' : shown + ' tasks';
    document.getElementById('pm-clear').hidden = !active;
    document.getElementById('pm-none').hidden = shown > 0;
  }

  function toggle(field, value) {
    if (!filters[field].delete(value)) filters[field].add(value);
    applyFilters();
  }

  // Everything before and after a task, following "needs" in both directions.
  function chain(id) {
    var links = new Set(), ids = new Set([id]);
    function walk(from, next, link) {
      (next(from) || []).forEach(function (to) {
        links.add(link(from, to));
        if (!ids.has(to)) { ids.add(to); walk(to, next, link); }
      });
    }
    walk(id, function (i) { return tasks[i].needs; }, function (a, b) { return b + '>' + a; });
    walk(id, function (i) { return unlocks[i]; }, function (a, b) { return a + '>' + b; });
    return { links: links, ids: ids };
  }

  function mark(id) {
    var c = id ? chain(id) : { links: new Set(), ids: new Set() };
    all('[data-t]').forEach(function (el) {
      el.classList.toggle('sel', el.dataset.t === id);
      el.classList.toggle('on', c.ids.has(el.dataset.t));
    });
    all('.edge').forEach(function (e) {
      e.classList.toggle('on', e.dataset.links.split(' ').some(function (l) { return c.links.has(l); }));
    });
  }

  function list(ids, empty) {
    if (!ids || !ids.length) return '<p class="none">' + empty + '</p>';
    return '<ul>' + ids.map(function (i) {
      var t = tasks[i];
      return '<li><a href="#task-' + i + '"><span class="id s-' + t.status + '">' + i + '</span><span>' + esc(t.title) +
        '<span class="sub">' + data.status[t.status] + '</span></span></a></li>';
    }).join('') + '</ul>';
  }

  function open(id, focus) {
    var t = tasks[id];
    selected = id;
    panel.innerHTML =
      '<div class="p-bar"><button type="button" data-step="-1">Previous</button><button type="button" data-step="1">Next</button>' +
      '<button type="button" data-close>Close</button></div>' +
      '<span class="id s-' + t.status + '">' + id + '</span><h2 id="pm-title">' + esc(t.title) + '</h2><dl>' +
      '<dt>Status</dt><dd>' + data.status[t.status] + '</dd><dt>Owner</dt><dd>' + esc(t.owner) + '</dd>' +
      '<dt>Due</dt><dd' + (t.late === 'yes' ? ' class="late"' : '') + '><time>' + t.due + '</time><span class="late-tag">Late</span></dd>' +
      '<dt>Priority</dt><dd>' + data.priority[t.priority] + '</dd><dt>Package</dt><dd>' + esc(data.packages[t.package]) + '</dd></dl>' +
      (t.notes ? '<h3>Notes</h3><p>' + esc(t.notes) + '</p>' : '') +
      '<h3>Waits on</h3>' + list(t.needs, 'Nothing') + '<h3>Needed by</h3>' + list(unlocks[id], 'Nothing');
    panel.hidden = false;
    panel.scrollTop = 0;
    root.classList.add('open');
    mark(id);
    if (focus) panel.focus({ preventScroll: true });
  }

  function select(id, from) {
    if (from) opener = from;
    // replaceState does not make the browser jump to the row, unlike setting the hash.
    history.replaceState(null, '', '#task-' + id);
    open(id, !!from);
  }

  function close() {
    if (panel.hidden) return;
    panel.hidden = true;
    root.classList.remove('open');
    var back = opener || root.querySelector('.chip[data-t="' + selected + '"]');
    selected = opener = null;
    mark(null);
    history.replaceState(null, '', location.pathname + location.search);
    back.focus({ preventScroll: true });
  }

  function step(by) {
    var rows = all('tbody tr').filter(function (r) { return !r.hidden; }).map(function (r) { return r.dataset.t; });
    if (!rows.length) return;
    var at = rows.indexOf(selected);
    select(rows[at < 0 ? 0 : (at + by + rows.length) % rows.length]);
    panel.querySelector('[data-step="' + by + '"]').focus();
  }

  function sortBy(th) {
    var i = th.cellIndex, down = th.getAttribute('aria-sort') === 'ascending';
    all('th').forEach(function (h) { h.removeAttribute('aria-sort'); });
    th.setAttribute('aria-sort', down ? 'descending' : 'ascending');
    var key = function (r) { return r.cells[i].dataset.s; };
    all('tbody tr').sort(function (a, b) {
      return key(a).localeCompare(key(b), undefined, { numeric: true }) * (down ? -1 : 1);
    }).forEach(function (r) { body.appendChild(r); });
  }

  root.addEventListener('click', function (e) {
    var hit = function (sel) { return e.target.closest(sel); }, el;
    if ((el = hit('#pm-panel a'))) {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      select(el.hash.slice(6));
      panel.focus({ preventScroll: true });
    }
    else if (hit('[data-close]')) close();
    else if ((el = hit('[data-step]'))) step(Number(el.dataset.step));
    else if ((el = hit('.fb'))) toggle(el.dataset.f, el.dataset.v);
    else if (hit('#pm-clear')) {
      Object.keys(filters).forEach(function (f) { filters[f].clear(); });
      applyFilters();
      root.querySelector('.fb').focus();
    }
    else if ((el = hit('.sort'))) sortBy(el.closest('th'));
    else if ((el = hit('[data-t]'))) select(el.dataset.t, el.matches('tr') ? el.querySelector('button') : el);
    else if ((el = hit('.box'))) toggle('package', el.dataset.p);
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') close();
    // SVG groups do not turn Enter and Space into clicks by themselves.
    var el = e.target.closest && e.target.closest('svg [role="button"]');
    if (el && root.contains(el) && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault();
      el.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    }
  });

  function fromHash() {
    var id = location.hash.indexOf('#task-') === 0 && location.hash.slice(6);
    if (id && Object.prototype.hasOwnProperty.call(tasks, id)) open(id, false);
  }
  window.addEventListener('hashchange', fromHash);
  fromHash();
})();
