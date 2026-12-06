/* ORI web demo: tabs, examples, file loading, one POST to api/check.php, and a readable report.
   Results are built with textContent only (no HTML from the server or from the files). */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  /* ---------------- teks dwibahasa ---------------- */
  const T = {
    en: {
      tagline: 'Open Research Infrastructure', home: 'basyid.dev',
      h1: 'Check a submission before you upload it.',
      lead: 'ORI validates a submission CSV against a contract, checks it against the sample file, and estimates your rank from a leaderboard snapshot. This demo runs the real ORI command line on the server in a temporary folder that is deleted right after. Nothing is stored.',
      tab_validate: 'Check a submission', tab_simulate: 'Kaggle dry run',
      examples: 'Examples:', ex_good: 'valid file', ex_bad: 'file with errors', ex_clear: 'clear',
      f_submission: 'Submission CSV', f_contract: 'Contract (YAML)', f_reference: 'Reference CSV', f_sample: 'Sample submission CSV',
      f_board: 'Leaderboard snapshot CSV', f_score: 'Your score', f_direction: 'Better is', higher: 'higher', lower: 'lower',
      req: 'required', opt: 'optional', h_reference: 'Usually the sample submission: ORI checks that the IDs match.',
      run: 'Run ORI', running: 'Running ORI…',
      about_h: 'About ORI',
      about_p: 'Open Research Infrastructure is a local-first Python CLI: validate CSV files, record what produced each score, and compare runs without fooling yourself. It needs no account and makes no network requests. Install it from the repository and run ori --help.',
      foot: 'Demo limits: 2 MB per CSV, 15 s per run. Files are deleted after each run.',
      valid: '✓ Valid', invalid: '✗ Not valid', ready: 'Ready to submit', not_ready: 'Not ready to submit',
      rows: 'rows checked', no_issues: 'No issues found.', issues: 'Issues',
      c_code: 'Code', c_sev: 'Severity', c_col: 'Column', c_rows: 'Rows', c_count: 'Count', c_msg: 'Message',
      rank_h: 'Estimated rank', rank_of: 'of {0}', top: 'top {0}%', above: 'next score above', below: 'next score below', beats: 'beats every score on the board',
      same_as: 'Same as running:', exit: 'exit code',
      e_missing: 'Fill in: {0}.', e_network: 'Could not reach the server.', e_busy: 'The demo is busy. Try again in a few seconds.',
      e_large: 'A file is too large for the demo (2 MB per CSV).', e_timeout: 'ORI took longer than the demo allows (15 s).',
      e_score: 'Your score must be a number, e.g. 0.81.', e_board: 'Add a leaderboard CSV to estimate the rank.', e_server: 'Server error.',
      e_install: 'The demo is not installed on this server yet.', file_big: 'larger than 2 MB',
    },
    id: {
      tagline: 'Open Research Infrastructure', home: 'basyid.dev',
      h1: 'Periksa berkas submission sebelum diunggah.',
      lead: 'ORI memvalidasi CSV submission terhadap sebuah contract, mencocokkannya dengan berkas sample, dan memperkirakan rank Anda dari snapshot leaderboard. Demo ini menjalankan CLI ORI yang asli di server, di folder sementara yang langsung dihapus setelahnya. Tidak ada yang disimpan.',
      tab_validate: 'Periksa submission', tab_simulate: 'Uji coba Kaggle',
      examples: 'Contoh:', ex_good: 'berkas valid', ex_bad: 'berkas bermasalah', ex_clear: 'kosongkan',
      f_submission: 'CSV submission', f_contract: 'Contract (YAML)', f_reference: 'CSV referensi', f_sample: 'CSV sample submission',
      f_board: 'Snapshot leaderboard (CSV)', f_score: 'Skor Anda', f_direction: 'Lebih baik bila', higher: 'lebih tinggi', lower: 'lebih rendah',
      req: 'wajib', opt: 'opsional', h_reference: 'Biasanya sample submission: ORI memeriksa ID-nya sama.',
      run: 'Jalankan ORI', running: 'Menjalankan ORI…',
      about_h: 'Tentang ORI',
      about_p: 'Open Research Infrastructure adalah CLI Python yang berjalan lokal: validasi berkas CSV, catat apa yang menghasilkan setiap skor, dan bandingkan run tanpa menipu diri sendiri. Tanpa akun dan tanpa akses jaringan. Pasang dari repositori lalu jalankan ori --help.',
      foot: 'Batas demo: 2 MB per CSV, 15 detik per run. Berkas dihapus setelah setiap run.',
      valid: '✓ Valid', invalid: '✗ Tidak valid', ready: 'Siap di-submit', not_ready: 'Belum siap di-submit',
      rows: 'baris diperiksa', no_issues: 'Tidak ada masalah.', issues: 'Masalah',
      c_code: 'Kode', c_sev: 'Tingkat', c_col: 'Kolom', c_rows: 'Baris', c_count: 'Jumlah', c_msg: 'Pesan',
      rank_h: 'Perkiraan rank', rank_of: 'dari {0}', top: '{0}% teratas', above: 'skor terdekat di atas', below: 'skor terdekat di bawah', beats: 'mengalahkan semua skor di leaderboard',
      same_as: 'Sama dengan menjalankan:', exit: 'kode keluar',
      e_missing: 'Isi dulu: {0}.', e_network: 'Tidak bisa menghubungi server.', e_busy: 'Demo sedang sibuk. Coba lagi beberapa detik lagi.',
      e_large: 'Ada berkas yang terlalu besar untuk demo (2 MB per CSV).', e_timeout: 'ORI butuh waktu lebih lama dari batas demo (15 detik).',
      e_score: 'Skor harus berupa angka, mis. 0.81.', e_board: 'Tambahkan CSV leaderboard untuk memperkirakan rank.', e_server: 'Galat server.',
      e_install: 'Demo belum terpasang di server ini.', file_big: 'lebih dari 2 MB',
    },
  };
  const stored = (() => { try { return localStorage.getItem('ori.lang'); } catch { return null; } })();
  const qs = new URLSearchParams(location.search).get('lang');
  let lang = [qs, stored, (navigator.language || 'en').slice(0, 2)].find((x) => x === 'en' || x === 'id') || 'en';
  const t = (k, ...a) => (T[lang][k] ?? T.en[k] ?? k).replace(/\{(\d)\}/g, (_, i) => a[i]);

  function applyLang() {
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-t]').forEach((n) => {
      const v = t(n.dataset.t);
      if (n.dataset.t === 'about_p') {           // satu kata kode di dalam paragraf
        n.textContent = '';
        const parts = v.split('ori --help');
        n.append(parts[0], el('code', null, 'ori --help'), parts[1] || '');
      } else n.textContent = v;
    });
    document.querySelectorAll('[data-lang]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === lang)));
    if (last) render(last);
  }

  /* ---------------- contoh ---------------- */
  const CONTRACT = 'schema_version: "1.0"\nsubmission:\n  id_column: id\n  columns:\n    id: {type: int}\n    prediction: {type: float, min: 0, max: 1}\n  rows: {exact: 5}\n  require_order: false\n';
  const SAMPLE = 'id,prediction\n1,0.5\n2,0.5\n3,0.5\n4,0.5\n5,0.5\n';
  const EX = {
    good: { submission: 'id,prediction\n1,0.12\n2,0.87\n3,0.40\n4,0.95\n5,0.03\n', contract: CONTRACT, reference: SAMPLE, sample: SAMPLE,
      board: 'Rank,TeamName,Score\n1,Team Aurora,0.912\n2,deep-lynx,0.905\n3,Rhea,0.881\n4,Nadir,0.874\n5,Kepler,0.861\n6,blue whale,0.842\n7,Tuna,0.820\n', score: '0.87', direction: 'higher' },
    bad: { submission: 'id,prediction\n1,0.12\n2,1.40\n2,0.40\n4,high\n', contract: CONTRACT, reference: SAMPLE, sample: SAMPLE,
      board: '', score: '', direction: 'higher' },
  };
  const FIELDS = ['submission', 'contract', 'reference', 'sample', 'board'];
  const input = (k) => $('f-' + k);

  function fill(name) {
    const ex = EX[name] || {};
    for (const k of FIELDS) { input(k).value = ex[k] || ''; showSize(k); }
    $('f-score').value = ex.score || '';
    $('f-direction').value = ex.direction || 'higher';
  }

  /* ---------------- tab ---------------- */
  let mode = 'validate';
  function setMode(m) {
    mode = m;
    document.querySelectorAll('.tabs [data-mode]').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.mode === m)));
    document.querySelectorAll('.field[data-mode]').forEach((f) => { f.hidden = f.dataset.mode !== m; });
    try { history.replaceState(null, '', '#' + m); } catch { /* abaikan */ }
  }

  /* ---------------- berkas lokal ---------------- */
  const MAX = 2 * 1024 * 1024;
  function showSize(k) {
    const s = input(k).closest('.field').querySelector('.size');
    const n = new Blob([input(k).value]).size;
    s.textContent = n ? (n > MAX ? '⚠ ' + t('file_big') : (n < 1024 ? n + ' B' : (n / 1024).toFixed(1) + ' KB')) : '';
  }
  document.querySelectorAll('input[type=file]').forEach((fi) => fi.addEventListener('change', async () => {
    const f = fi.files && fi.files[0];
    if (!f) return;
    input(fi.dataset.target).value = await f.text();
    showSize(fi.dataset.target);
  }));
  FIELDS.forEach((k) => input(k).addEventListener('input', () => showSize(k)));

  /* ---------------- jalankan ---------------- */
  let last = null;
  async function run(ev) {
    ev.preventDefault();
    const need = mode === 'validate' ? ['submission', 'contract'] : ['submission', 'contract', 'sample'];
    const missing = need.filter((k) => !input(k).value.trim()).map((k) => t('f_' + k));
    if (missing.length) { status(t('e_missing', missing.join(', ')), true); return; }
    const body = { mode, files: {} };
    for (const k of need) body.files[k] = input(k).value;
    if (mode === 'validate' && input('reference').value.trim()) body.files.reference = input('reference').value;
    if (mode === 'simulate') {
      const score = $('f-score').value.trim();
      if (input('board').value.trim() || score) {
        if (!input('board').value.trim()) { status(t('e_board'), true); return; }
        if (!/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(score)) { status(t('e_score'), true); return; }
        body.files.board = input('board').value;
        body.score = score;
        body.direction = $('f-direction').value;
      }
    }
    $('run').disabled = true;
    status(t('running'));
    let res, j = null;
    try {
      res = await fetch('api/check.php', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      try { j = await res.json(); } catch { j = null; }
    } catch { status(t('e_network'), true); $('run').disabled = false; return; }
    $('run').disabled = false;
    if (!res.ok || !j || !j.ok) {
      const e = j && j.error;
      const msg = e === 'busy' ? t('e_busy') : e === 'timeout' ? t('e_timeout') : res.status === 413 || /^too_large/.test(e || '') ? t('e_large')
        : e === 'invalid_score' ? t('e_score') : e === 'missing_board' ? t('e_board') : e === 'not_installed' ? t('e_install') : res.status === 429 ? t('e_busy') : t('e_server');
      status(msg, true);
      return;
    }
    status('');
    last = { ...j, mode };
    render(last);
    $('out').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  function status(msg, bad) { const s = $('status'); s.textContent = msg; s.style.color = bad ? 'var(--bad)' : ''; }

  /* ---------------- laporan ---------------- */
  function issuesTable(issues) {
    if (!issues || !issues.length) return el('p', 'muted', t('no_issues'));
    const wrap = el('div', 'tbl');
    const tb = el('table');
    const head = el('tr');
    ['c_code', 'c_sev', 'c_col', 'c_rows', 'c_count', 'c_msg'].forEach((k) => head.append(el('th', null, t(k))));
    tb.append(el('thead'), el('tbody'));
    tb.tHead.append(head);
    for (const i of issues) {
      const tr = el('tr');
      tr.append(el('td', 'code', i.code), el('td', 'sev-' + i.severity, i.severity), el('td', null, i.column ?? '—'),
        el('td', null, Array.isArray(i.rows) && i.rows.length ? i.rows.join(', ') + (i.count > i.rows.length ? ', …' : '') : '—'),
        el('td', null, String(i.count ?? '')), el('td', null, i.message ?? ''));
      tb.tBodies[0].append(tr);
    }
    wrap.append(tb);
    return wrap;
  }
  function render(j) {
    const out = $('out');
    out.textContent = '';
    out.hidden = false;
    const doc = j.result;
    if (!doc) {
      out.append(el('div', 'verdict', null));
      out.firstChild.append(el('span', 'badge bad', t('invalid')), el('span', 'muted', `${t('exit')} ${j.exit}`));
      out.append(el('p', 'err', j.error || t('e_server')));
    } else {
      const report = doc.kind === 'kaggle_simulation' ? doc.validation : doc;
      const v = el('div', 'verdict');
      v.append(el('span', 'badge ' + (report.valid ? 'ok' : 'bad'), report.valid ? t('valid') : t('invalid')));
      if (doc.kind === 'kaggle_simulation') v.append(el('span', 'badge ' + (doc.ready ? 'ok' : 'warn'), doc.ready ? t('ready') : t('not_ready')));
      v.append(el('span', 'muted', `${report.rows_checked ?? 0} ${t('rows')} · ${t('exit')} ${j.exit}`));
      out.append(v, el('h2', null, t('issues')), issuesTable(report.issues));
      const r = doc.kind === 'kaggle_simulation' ? doc.rank : null;
      if (r) {
        const box = el('div', 'rank');
        box.append(el('div', 'big', '#' + r.rank), el('div', null, `${t('rank_of', r.of)} · ${t('top', Number(r.percentile).toFixed(1))}`));
        if (r.beats_best) box.append(el('div', 'muted', ''), el('div', null, t('beats')));
        if (r.above !== null && r.above !== undefined) box.append(el('div', 'muted', t('above')), el('div', 'code', String(r.above)));
        if (r.below !== null && r.below !== undefined) box.append(el('div', 'muted', t('below')), el('div', 'code', String(r.below)));
        box.append(el('p', 'caveat', r.caveat));
        out.append(el('h2', null, t('rank_h')), box);
      }
      if (j.error) out.append(el('p', 'err', j.error));
    }
    const cmd = el('p', 'cmd', t('same_as') + ' ');
    cmd.append(el('code', null, j.command));
    out.append(cmd);
  }

  /* ---------------- mulai ---------------- */
  document.querySelectorAll('.tabs [data-mode]').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
  document.querySelectorAll('[data-example]').forEach((b) => b.addEventListener('click', () => fill(b.dataset.example)));
  document.querySelectorAll('[data-lang]').forEach((b) => b.addEventListener('click', () => {
    lang = b.dataset.lang;
    try { localStorage.setItem('ori.lang', lang); } catch { /* mode privat */ }
    applyLang();
  }));
  $('pane').addEventListener('submit', run);
  setMode(location.hash === '#simulate' ? 'simulate' : 'validate');
  fill('good');
  applyLang();
})();
