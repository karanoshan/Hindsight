// Hindsight UI: live search, filters, load-more, theme, image viewer, small page helpers.
(() => {
  const root = document.documentElement;
  const form = document.getElementById('f');
  const q = document.getElementById('q');
  const region = document.getElementById('region');
  const mobile = window.matchMedia('(max-width: 880px)');

  // ---------------------------------------------------------------- theme
  document.getElementById('theme-toggle')?.addEventListener('click', () => {
    const isDark = root.dataset.theme
      ? root.dataset.theme === 'dark'
      : window.matchMedia('(prefers-color-scheme: dark)').matches;
    const next = isDark ? 'light' : 'dark';
    root.dataset.theme = next;
    try { localStorage.setItem('hindsight-theme', next); } catch (e) { /* private mode */ }
  });

  // ---------------------------------------------------------------- "/" focuses search
  document.addEventListener('keydown', (e) => {
    const tag = (document.activeElement && document.activeElement.tagName) || '';
    if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !/INPUT|TEXTAREA|SELECT/.test(tag)) {
      e.preventDefault();
      q?.focus();
      q?.select();
    }
  });

  // ---------------------------------------------------------------- back link
  document.querySelectorAll('[data-back]').forEach((a) => {
    a.addEventListener('click', (e) => {
      if (document.referrer && new URL(document.referrer).origin === location.origin && history.length > 1) {
        e.preventDefault();
        history.back();
      }
    });
  });

  // ---------------------------------------------------------------- live search (search page only)
  if (region && form) {
    let ctrl = null;
    let timer = null;
    let filtersOpen = !mobile.matches;

    const buildParams = () => {
      const p = new URLSearchParams();
      for (const [k, v] of new FormData(form)) {
        if (v === '') continue;
        if (k === 'view' && v === 'list') continue;
        if (k === 'sort') {
          const sel = form.ownerDocument.querySelector('select[name="sort"]');
          if (sel && sel.dataset.default) continue;   // user never picked a sort: let the server choose
        }
        p.append(k, v);
      }
      return p;
    };

    // Filters: always open on desktop; collapsible on phones (remembering the choice across refreshes).
    const syncFilters = () => {
      region.querySelectorAll('.filters-panel').forEach((d) => { d.open = mobile.matches ? filtersOpen : true; });
    };
    const afterSwap = () => {
      region.querySelectorAll('.filters-panel').forEach((d) => {
        d.querySelector('summary').addEventListener('click', (e) => { if (!mobile.matches) e.preventDefault(); });
        d.addEventListener('toggle', () => { if (mobile.matches) filtersOpen = d.open; });
      });
      syncFilters();
    };
    mobile.addEventListener('change', syncFilters);
    afterSwap();

    const refresh = async (params, push) => {
      if (ctrl) ctrl.abort();
      ctrl = new AbortController();
      region.classList.add('loading');
      try {
        const res = await fetch('/partials/results?' + params.toString(), { signal: ctrl.signal });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        region.innerHTML = await res.text();
        const url = '/' + (params.toString() ? '?' + params.toString() : '');
        history[push ? 'pushState' : 'replaceState'](null, '', url);
        document.title = (params.get('q') ? params.get('q') + ' · ' : '') + 'Hindsight';
        afterSwap();
      } catch (err) {
        if (err.name !== 'AbortError') console.error(err);
      } finally {
        region.classList.remove('loading');
      }
    };

    q.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => refresh(buildParams(), false), 220);
    });
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      clearTimeout(timer);
      refresh(buildParams(), true);
    });
    document.addEventListener('change', (e) => {
      const el = e.target;
      if (el === q || el.form !== form) return;
      if (el.name === 'sort') delete el.dataset.default;
      refresh(buildParams(), true);
    });

    region.addEventListener('click', async (e) => {
      const more = e.target.closest('[data-more]');
      if (more) {
        e.preventDefault();
        more.disabled = true;
        more.textContent = 'Loading…';
        try {
          const res = await fetch(more.dataset.more);
          const html = await res.text();
          const wrap = more.closest('.load-more');
          wrap.insertAdjacentHTML('beforebegin', html);
          wrap.remove();
        } catch (err) {
          more.disabled = false;
          more.textContent = 'Load more (retry)';
        }
        return;
      }
      const showAll = e.target.closest('[data-show-all]');
      if (showAll) {
        const facet = showAll.closest('[data-collapsible]');
        facet.classList.toggle('show-all');
        showAll.textContent = facet.classList.contains('show-all') ? 'Show fewer' : showAll.textContent.replace('fewer', 'all');
        return;
      }
      const nav = e.target.closest('a[data-nav]');
      if (nav && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
        e.preventDefault();
        const params = new URL(nav.href).searchParams;
        q.value = params.get('q') || '';
        refresh(params, true);
      }
    });

    window.addEventListener('popstate', () => {
      const params = new URLSearchParams(location.search);
      q.value = params.get('q') || '';
      refresh(params, false);
    });
  }

  // ---------------------------------------------------------------- image viewer (bookmark page)
  const lb = document.getElementById('lightbox');
  if (lb) {
    const items = Array.from(document.querySelectorAll('[data-lb]'));
    const img = lb.querySelector('img');
    const cap = lb.querySelector('figcaption');
    let i = 0;
    let opener = null;
    const show = (n) => {
      i = (n + items.length) % items.length;
      const it = items[i];
      img.src = it.dataset.src;
      img.alt = it.querySelector('img')?.alt || '';
      cap.textContent = (items.length > 1 ? `${i + 1} / ${items.length}` : '') +
        (it.dataset.caption ? (items.length > 1 ? ' · ' : '') + it.dataset.caption : '');
    };
    const open = (n, from) => {
      opener = from;
      show(n);
      lb.hidden = false;
      document.body.classList.add('no-scroll');
      lb.querySelector('.lb-close').focus();
    };
    const close = () => {
      lb.hidden = true;
      document.body.classList.remove('no-scroll');
      img.removeAttribute('src');
      opener?.focus();
    };
    if (items.length < 2) lb.querySelectorAll('.lb-prev, .lb-next').forEach((b) => { b.hidden = true; });
    items.forEach((b, n) => b.addEventListener('click', () => open(n, b)));
    lb.querySelector('.lb-close').addEventListener('click', close);
    lb.querySelector('.lb-prev').addEventListener('click', () => show(i - 1));
    lb.querySelector('.lb-next').addEventListener('click', () => show(i + 1));
    lb.addEventListener('click', (e) => { if (e.target === lb || e.target.tagName === 'FIGURE') close(); });
    document.addEventListener('keydown', (e) => {
      if (lb.hidden) return;
      if (e.key === 'Escape') close();
      else if (e.key === 'ArrowRight') show(i + 1);
      else if (e.key === 'ArrowLeft') show(i - 1);
      else if (e.key === 'Tab') {                       // keep focus inside the dialog
        const f = Array.from(lb.querySelectorAll('button:not([hidden])'));
        const idx = f.indexOf(document.activeElement);
        e.preventDefault();
        f[(idx + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
      }
    });
  }

  // ---------------------------------------------------------------- authors filter
  const af = document.getElementById('author-filter');
  if (af) {
    const rows = Array.from(document.querySelectorAll('[data-author]'));
    const empty = document.getElementById('author-empty');
    af.addEventListener('input', () => {
      const v = af.value.trim().toLowerCase();
      let shown = 0;
      rows.forEach((r) => {
        const ok = !v || r.dataset.author.includes(v);
        r.hidden = !ok;
        shown += ok ? 1 : 0;
      });
      empty.hidden = shown > 0;
    });
  }

  // ---------------------------------------------------------------- settings form
  const sf = document.getElementById('settings-form');
  if (sf) {
    const out = document.getElementById('settings-out');
    const post = (body) => fetch('/api/settings', {
      method: 'POST', headers: { 'X-Requested-With': 'hindsight', 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    // show base URL / key fields only for providers that use them
    const syncProviderFields = () => {
      sf.querySelectorAll('fieldset[data-section]').forEach((fs) => {
        const prov = fs.querySelector('[data-key="provider"]');
        fs.querySelectorAll('[data-only-for]').forEach((f) => {
          if (f.dataset.onlyFor) f.hidden = !prov || !f.dataset.onlyFor.split(',').includes(prov.value);
        });
        if (!prov || !['embeddings', 'chat'].includes(fs.dataset.section)) return;   // base URL / key fields
        const remote = ['ollama', 'openai_compat', 'anthropic', 'gemini'].includes(prov.value);
        const needsKey = ['openai_compat', 'anthropic', 'gemini'].includes(prov.value);
        const lister = fs.querySelector('[data-load-models]');
        if (lister) lister.hidden = !['gemini', 'openai_compat'].includes(prov.value);
        fs.querySelectorAll('[data-provider-field="True"]').forEach((f) => {
          const key = f.querySelector('[data-key]')?.dataset.key;
          f.hidden = key === 'api_key_env' ? !needsKey : !remote;
        });
        const secret = fs.querySelector('[data-secret-for]')?.closest('.field');
        if (secret) secret.hidden = !needsKey;
      });
    };
    sf.addEventListener('change', (e) => { if (e.target.dataset.key === 'provider') syncProviderFields(); });
    syncProviderFields();

    sf.addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = { _secrets: {} };
      sf.querySelectorAll('fieldset[data-section]').forEach((fs) => {
        const sec = fs.dataset.section;
        body[sec] = {};
        fs.querySelectorAll('[data-key]').forEach((el) => {
          body[sec][el.dataset.key] = el.dataset.type === 'bool' ? el.checked : el.value;
        });
        const secret = fs.querySelector('[data-secret-for]');
        const envName = body[sec].api_key_env;
        if (secret && secret.value && envName) body._secrets[envName] = secret.value;
      });
      out.textContent = 'Saving…';
      try {
        const res = await post(body);
        const j = await res.json();
        if (!res.ok) { out.textContent = 'Not saved: ' + (j.errors || [j.detail]).join('; '); return; }
        out.textContent = `Saved. Mode ${j.mode}: ${j.reason}` + (j.restart ? ' Restart the app to apply server/file changes.' : '');
        sf.querySelectorAll('[data-secret-for]').forEach((s) => { s.value = ''; });
      } catch (err) {
        out.textContent = 'Not saved: ' + err;
      }
    });
    sf.querySelectorAll('[data-load-models]').forEach((box) => box.querySelector('button').addEventListener('click', async () => {
      const fs = box.closest('fieldset');
      const val = (k) => fs.querySelector(`[data-key="${k}"]`)?.value || '';
      const msg = box.querySelector('[role=status]');
      msg.textContent = 'Asking the provider…';
      try {
        const res = await fetch('/api/models', { method: 'POST', headers: { 'X-Requested-With': 'hindsight', 'Content-Type': 'application/json' },
          body: JSON.stringify({ section: box.dataset.loadModels, provider: val('provider'), base_url: val('base_url'),
            api_key_env: val('api_key_env'), api_key: fs.querySelector('[data-secret-for]')?.value || '' }) });
        const j = await res.json();
        if (!res.ok) throw new Error(j.detail || `HTTP ${res.status}`);
        const dl = document.getElementById(`models-${box.dataset.loadModels}`);
        dl.replaceChildren(...j.models.map((m) => { const o = document.createElement('option'); o.value = m; return o; }));
        msg.textContent = j.models.length ? `${j.models.length} models found: click the Model box to choose one.` : 'No models found for this key.';
      } catch (err) {
        msg.textContent = `Couldn't list models: ${err.message}`;
      }
    }));
    sf.querySelectorAll('[data-reset]').forEach((b) => b.addEventListener('click', () => {
      const ta = document.getElementById(b.dataset.reset);
      const tpl = document.getElementById(b.dataset.reset + '-default');
      if (ta && tpl) { ta.value = tpl.innerHTML.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&'); }
      out.textContent = 'Reset to the default. Save settings to apply.';
    }));
    sf.querySelectorAll('[data-clear-secret]').forEach((b) => b.addEventListener('click', async () => {
      const fs = b.closest('fieldset');
      const name = fs.querySelector('[data-key="api_key_env"]').value;
      const res = await post({ _secrets: { [name]: '' } });
      out.textContent = res.ok ? `Removed the saved key for ${name}.` : 'Could not remove the key.';
    }));
  }

  // ---------------------------------------------------------------- X sync panel
  const sp = document.getElementById('sync-panel');
  if (sp) {
    const box = document.getElementById('job');
    const stateEl = document.getElementById('job-state');
    const stepEl = document.getElementById('job-step');
    const logEl = document.getElementById('job-log');
    let timer = null;
    const render = (j) => {
      box.hidden = j.state === 'idle';
      stateEl.textContent = j.state;
      stateEl.dataset.state = j.state;
      stepEl.textContent = j.step || '';
      logEl.textContent = (j.log || []).join('\n');
      logEl.scrollTop = logEl.scrollHeight;
      const stopB = document.getElementById('sync-stop');
      if (stopB) {
        stopB.hidden = !(j.state === 'running' && (j.kind || '').startsWith('sync') && j.phase !== 'save');
        stopB.disabled = !!j.stopping;
        stopB.textContent = j.stopping ? 'Stopping…' : 'Stop sync';
      }
    };
    const poll = async () => {
      try {
        const r = await (await fetch('/api/sync')).json();
        render(r.job);
        if (r.job.state === 'running') timer = setTimeout(poll, 2000);
        else if (r.job.state === 'done') setTimeout(() => location.reload(), 2500);
      } catch (e) { timer = setTimeout(poll, 4000); }
    };
    if (stateEl && stateEl.textContent.trim() === 'running') poll();
    sp.querySelectorAll('[data-sync]').forEach((b) => b.addEventListener('click', async () => {
      const action = b.dataset.sync;
      if (action === 'disconnect' && !confirm('Forget the app\'s X login? You will need to Connect again before syncing.')) return;
      if (action === 'full' && !confirm('Full sync re-reads all your bookmarks (this can take a long time) and, once it has '
        + 'finished successfully, removes bookmarks you have deleted on X. If it fails, nothing is removed. Start?')) return;
      if (action === 'stop' && !confirm('Stop the sync now? Every bookmark finished so far is kept and saved; '
        + 'the bookmark in progress is left for next time. A stopped Full sync removes nothing.')) return;
      b.disabled = true;
      try {
        const res = await fetch('/api/sync/' + action, { method: 'POST', headers: { 'X-Requested-With': 'hindsight' } });
        const j = await res.json();
        if (!res.ok) { alert(j.message); return; }
        if (action === 'disconnect') { location.reload(); return; }
        render(j.job);
        clearTimeout(timer);
        poll();
      } finally {
        if (action !== 'stop') b.disabled = false;     // the Stop button stays "Stopping…" until the job ends
      }
    }));
  }

  // ---------------------------------------------------------------- Ask: search, tick, ask, follow up
  const askRoot = document.getElementById('ask');
  if (askRoot) {
    const H = { 'X-Requested-With': 'hindsight', 'Content-Type': 'application/json' };
    const $ = (id) => document.getElementById(id);
    const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
    const fmt = (iso) => { try { return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }); } catch (e) { return (iso || '').slice(0, 10); } };
    const chatOk = askRoot.dataset.chatOk === 'true';
    const MAX = Number(askRoot.dataset.max) || 8;
    const thread = $('thread'), results = $('results'), searchPanel = $('search-panel');
    const askForm = $('ask-form'), qEl = $('ask-q'), goB = $('ask-go'), picked = $('ask-picked');
    const selected = new Map();          // id -> result, in ticking order
    let last = null;                     // {query, filters, page}
    const conv = () => askRoot.dataset.conv || null;
    const filters = () => ({ author: $('ask-author').value.trim(), lang: $('ask-lang').value,
      since: $('ask-since').value, until: $('ask-until').value });
    const post = async (url, body) => {
      const res = await fetch(url, { method: 'POST', headers: H, body: JSON.stringify(body) });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(j.detail || `HTTP ${res.status}`);
      return j;
    };
    const sentPanel = (req) => {
      const d = el('details', 'sent');
      d.append(el('summary', null, 'Show exactly what was sent'), el('pre', 'sent-json', JSON.stringify(req, null, 2)));
      return d;
    };

    const updatePicked = () => {
      const n = selected.size;
      if (conv()) {
        picked.textContent = n ? `${n} new bookmark${n > 1 ? 's' : ''} ticked, added to this conversation's sources.`
                               : 'Uses the sources in this conversation.';
        goB.textContent = 'Ask a follow-up';
      } else {
        picked.textContent = n ? `${n} of up to ${MAX} bookmarks ticked.` : 'Tick at least one result.';
        goB.textContent = 'Ask about these results';
      }
      goB.disabled = !chatOk || (!conv() && n === 0);
      results.querySelectorAll('input[type=checkbox]').forEach((cb) => { cb.disabled = !cb.checked && n >= MAX; });
    };

    const renderResults = (j, append) => {
      if (!append) { results.replaceChildren(); selected.clear(); }
      let head = results.querySelector('.ask-results-head');
      if (!head) { head = el('p', 'ask-results-head muted small'); results.append(head); }
      head.textContent = j.total ? `${j.total} result${j.total > 1 ? 's' : ''}` +
        (j.relaxed ? ' (no bookmark has every word; showing partial matches)' : '') +
        (j.reranked ? ', ordered by relevance' : '') + `. The top ${MAX} are ticked; change them as you like.`
        : 'No bookmarks matched. Try other words or fewer filters.';
      (j.notes || []).forEach((n) => results.append(el('p', 'notice notice-warn', n)));
      let ul = results.querySelector('ul.src-pick');
      if (!ul) { ul = el('ul', 'src-pick'); results.append(ul); }
      j.results.forEach((r, i) => {
        const li = el('li');
        const lab = el('label');
        const cb = el('input'); cb.type = 'checkbox'; cb.value = r.id;
        cb.checked = !append && i < MAX;
        if (cb.checked) selected.set(r.id, r);
        cb.addEventListener('change', () => {
          if (cb.checked) { if (selected.size >= MAX) { cb.checked = false; return; } selected.set(r.id, r); }
          else selected.delete(r.id);
          updatePicked();
        });
        const head2 = el('span', 'src-head');
        head2.append(el('strong', null, r.author), el('span', 'muted', ` · ${fmt(r.created)}` +
          (r.thread_length > 1 ? ` · ${r.thread_length}-tweet thread` : '') + (r.media_count ? ` · ${r.media_count} media` : '')));
        if (r.match === 'meaning') head2.append(el('span', 'badge badge-meaning', 'Similar meaning'));
        const body = el('span', 'src-text'); body.innerHTML = r.snippet_html;   // server-escaped, highlighted
        lab.append(cb, head2, body);
        const open = el('a', 'small', 'Open'); open.href = `/b/${encodeURIComponent(r.id)}`; open.target = '_blank';
        li.append(lab, open); ul.append(li);
      });
      results.querySelector('.ask-more')?.remove();
      if (j.has_more) {
        const more = el('button', 'btn btn-ghost ask-more', 'Load more'); more.type = 'button';
        more.onclick = () => runSearch(last.page + 1);
        results.append(more);
      }
      askForm.hidden = false;
      updatePicked();
    };

    const runSearch = async (page = 1) => {
      const query = page === 1 ? $('ask-query').value.trim() : last.query;
      if (!query) { $('ask-query').focus(); return; }
      const f = page === 1 ? filters() : last.filters;
      const b = $('ask-search-go'); b.disabled = true; b.textContent = 'Searching…';
      try {
        const j = await post('/api/ask/search', { query, filters: f, page });
        last = { query, filters: f, page: j.page };
        renderResults(j, page > 1);
        if (page === 1) qEl.focus();
      } catch (err) {
        results.replaceChildren(el('p', 'notice notice-warn', `Search failed: ${err.message}`));
      } finally { b.disabled = false; b.textContent = 'Search'; }
    };
    $('ask-search').addEventListener('submit', (e) => { e.preventDefault(); runSearch(1); });
    $('search-again')?.addEventListener('click', () => {
      searchPanel.hidden = false; $('search-again-row').hidden = true; $('ask-query').focus();
    });

    const addConvo = (id, title) => {
      const ul = $('convo-list');
      $('convo-empty')?.remove();
      ul.querySelectorAll('li.current').forEach((li) => li.classList.remove('current'));
      const li = el('li', 'current'); li.dataset.id = id;
      const a = el('a'); a.href = `/ask?c=${id}`;
      a.append(el('span', 'convo-title', title), el('span', 'muted small', 'just now · 1 question'));
      const del = el('button', 'icon-btn convo-del', '×'); del.type = 'button'; del.dataset.del = id; del.title = 'Delete';
      del.setAttribute('aria-label', `Delete conversation: ${title}`);
      li.append(a, del); ul.prepend(li);
    };

    const afterAnswer = () => {
      // the next question is a follow-up on the same sources; searching again is optional
      selected.clear(); results.replaceChildren(); last = null; $('ask-query').value = '';
      searchPanel.hidden = true;
      let row = $('search-again-row');
      if (!row) {
        row = el('p', 'actions'); row.id = 'search-again-row';
        const b = el('button', 'btn btn-ghost', 'Search again to add sources'); b.type = 'button'; b.id = 'search-again';
        b.onclick = () => { searchPanel.hidden = false; row.hidden = true; $('ask-query').focus(); };
        row.append(b); thread.after(row);
      }
      row.hidden = false;
      qEl.placeholder = 'Ask a follow-up…';
      updatePicked();
    };

    const runAnswer = async (question) => {
      const ids = [...selected.keys()];
      const turn = el('article', 'turn');
      turn.append(el('p', 'turn-q', question));
      if (ids.length && last) turn.append(el('p', 'turn-interp muted small', `Sources from the search “${last.query}”`));
      else if (conv()) turn.append(el('p', 'turn-interp muted small', 'Follow-up, using the sources above'));
      const chips = el('ol', 'src-chips');
      const ans = el('div', 'answer answer-streaming');
      const foot = el('div', 'turn-foot muted small');
      const status = el('span', null, 'Writing…');
      foot.append(status);
      turn.append(chips, ans, foot);
      thread.append(turn);
      turn.scrollIntoView({ behavior: 'smooth', block: 'start' });
      goB.disabled = true;
      let raw = '';
      try {
        const res = await fetch('/api/ask/answer', { method: 'POST', headers: H, body: JSON.stringify({
          question, source_ids: ids, conversation_id: conv(), query: last ? last.query : '',
          filters: last ? last.filters : {} }) });
        if (!res.ok) { const j = await res.json().catch(() => ({})); throw new Error(j.detail || `HTTP ${res.status}`); }
        const reader = res.body.getReader();
        const dec = new TextDecoder();
        let buf = '';
        const handle = (ev) => {
          if (ev.type === 'start') {
            [...ev.again, ...ev.sources].sort((a, b) => a.n - b.n).forEach((s) => {
              const li = el('li'); const a = el('a'); a.href = `/b/${encodeURIComponent(s.id)}`; a.title = (s.text || '').slice(0, 200);
              a.append(el('span', 'cite', String(s.n)), document.createTextNode(` ${s.author} · ${fmt(s.created)}`));
              li.append(a); chips.append(li);
            });
            if (!chips.children.length) chips.remove();
            status.textContent = `Writing with ${ev.model}…`;
            turn.append(sentPanel(ev.request));
          } else if (ev.type === 'text') {
            raw += ev.text; ans.textContent = raw;
          } else if (ev.type === 'error') {
            ans.classList.remove('answer-streaming');
            foot.replaceChildren(el('span', 'warn', `Failed: ${ev.message}`));
          } else if (ev.type === 'done') {
            ans.classList.remove('answer-streaming');
            ans.innerHTML = ev.html;   // server-escaped, with citation links
            foot.replaceChildren(el('span', null, `Written by ${ev.model} from your bookmarks.`));
            if (ev.fallback) foot.append(el('span', null, `${ev.fallback.from} declined; ${ev.fallback.to} answered.`));
            if (ev.refusal) foot.append(el('span', 'warn', `The model declined${ev.refusal.category ? ` (${ev.refusal.category})` : ''}.`));
            if (ev.citations.removed.length) foot.append(el('span', null, `Removed citation(s) that matched no source: ${ev.citations.removed.join(', ')}.`));
            if (!ev.citations.has_citations) foot.append(el('span', 'warn', 'No valid citations in this answer.'));
            const isNew = !conv();
            askRoot.dataset.conv = ev.conversation_id;
            history.replaceState(null, '', `/ask?c=${ev.conversation_id}`);
            if (isNew) addConvo(ev.conversation_id, question);
            afterAnswer();
          }
        };
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let i;
          while ((i = buf.indexOf('\n')) >= 0) {
            const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
            if (line) handle(JSON.parse(line));
          }
        }
      } catch (err) {
        ans.classList.remove('answer-streaming');
        foot.replaceChildren(el('span', 'warn', `Failed: ${err.message}`));
      } finally {
        updatePicked();
      }
    };

    askForm.addEventListener('submit', (e) => {
      e.preventDefault();
      const q = qEl.value.trim();
      if (!q || goB.disabled) return;
      qEl.value = '';
      runAnswer(q);
    });
    qEl.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) askForm.requestSubmit(); });

    document.addEventListener('click', async (e) => {
      const b = e.target.closest('[data-del]');
      if (!b) return;
      if (!confirm('Delete this conversation? This can’t be undone.')) return;
      const id = b.dataset.del;
      const res = await fetch(`/api/ask/conversations/${id}`, { method: 'DELETE', headers: H });
      if (!res.ok) { alert('Delete failed.'); return; }
      if (String(askRoot.dataset.conv) === String(id)) { location.href = '/ask'; return; }
      b.closest('li').remove();
    });
    updatePicked();
  }

  // ---------------------------------------------------------------- download local models (Status)
  const setupB = document.getElementById('setup-start');
  if (setupB) {
    const out = document.getElementById('setup-out');
    const logEl = document.getElementById('setup-log');
    const poll = async () => {
      try {
        const r = await (await fetch('/api/setup')).json();
        logEl.hidden = !r.job.log.length;
        logEl.textContent = r.job.log.join('\n');
        if (r.job.state === 'running') { setTimeout(poll, 2000); return; }
        if (r.job.state === 'done') { out.textContent = 'Done.'; setTimeout(() => location.reload(), 1500); }
        if (r.job.state === 'error') { out.textContent = `Failed: ${r.job.result?.error || ''}`; setupB.disabled = false; }
      } catch (e) { setTimeout(poll, 4000); }
    };
    setupB.addEventListener('click', async () => {
      setupB.disabled = true; setupB.textContent = 'Downloading…';
      const res = await fetch('/api/setup/start', { method: 'POST', headers: { 'X-Requested-With': 'hindsight' } });
      const j = await res.json();
      if (!res.ok) out.textContent = j.message;
      poll();
    });
    if (setupB.disabled) poll();
  }

  // ---------------------------------------------------------------- delete a bookmark
  const delB = document.querySelector('[data-delete-bookmark]');
  if (delB) {
    delB.addEventListener('click', async () => {
      if (!confirm(`Delete this bookmark from ${delB.dataset.who} everywhere in the app (search, images, export files)?\n\n` +
        'Get new bookmarks won’t bring it back. A Full sync will, if it’s still bookmarked on X.')) return;
      delB.disabled = true; delB.textContent = 'Deleting…';
      try {
        const res = await fetch(`/api/bookmarks/${encodeURIComponent(delB.dataset.deleteBookmark)}/delete`,
          { method: 'POST', headers: { 'X-Requested-With': 'hindsight' } });
        const j = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(j.detail || `HTTP ${res.status}`);
        const ref = document.referrer;
        location.href = ref && ref.startsWith(location.origin) && !ref.includes('/b/') ? ref : '/';
      } catch (err) {
        alert(`Not deleted: ${err.message}`);
        delB.disabled = false; delB.textContent = 'Delete';
      }
    });
  }

  // ---------------------------------------------------------------- image text (OCR) panel
  const op = document.getElementById('ocr-panel');
  if (op && document.getElementById('ocr-start')) {
    const startB = document.getElementById('ocr-start');
    const stopB = document.getElementById('ocr-stop');
    const out = document.getElementById('ocr-out');
    const box = document.getElementById('ocr-job');
    const st = document.getElementById('ocr-state');
    const step = document.getElementById('ocr-step');
    const cov = document.getElementById('ocr-cov');
    let t0 = null, d0 = 0;
    const render = (r) => {
      const j = r.job, c = r.coverage;
      box.hidden = j.state === 'idle';
      st.textContent = j.state; st.dataset.state = j.state;
      let eta = '';
      if (j.state === 'running' && j.done > d0 && t0) {
        const per = (Date.now() - t0) / (j.done - d0);
        eta = ` · about ${Math.max(1, Math.round(per * (j.total - j.done) / 60000))} min left`;
      }
      step.textContent = j.total ? `${j.done} / ${j.total} images${eta}` : (j.state === 'running' ? 'starting…' : '');
      if (j.error) step.textContent = j.error;
      cov.textContent = `${c.read} of ${c.images} images read · ${c.with_text} with text` + (c.complete ? ' · complete' : '');
      startB.hidden = j.state === 'running' || c.complete;
      stopB.hidden = j.state !== 'running';
      if (j.state === 'done' && j.result) out.textContent = `Done: ${j.result.with_text} of ${j.result.read} images had text` +
        (j.result.embedded != null ? `; ${j.result.embedded} chunk(s) embedded.` : '.');
      if (j.state === 'stopped') out.textContent = 'Stopped. Progress is saved; Continue picks up where it left off.';
    };
    const poll = async () => {
      try {
        const r = await (await fetch('/api/ocr')).json();
        if (r.job.state === 'running' && t0 === null) { t0 = Date.now(); d0 = r.job.done; }
        render(r);
        if (r.job.state === 'running') setTimeout(poll, 3000);
      } catch (e) { setTimeout(poll, 5000); }
    };
    const act = async (a) => {
      const res = await fetch('/api/ocr/' + a, { method: 'POST', headers: { 'X-Requested-With': 'hindsight' } });
      const j = await res.json();
      out.textContent = j.message;
      if (res.ok && a === 'start') { t0 = null; poll(); }
    };
    startB.addEventListener('click', () => act('start'));
    stopB.addEventListener('click', () => act('stop'));
    if (st.dataset.state === 'running') poll();
  }

  // ---------------------------------------------------------------- status page actions
  const describe = (path, ok, j) => {
    if (path === '/api/chat/test') {
      const c = j.chat || {};
      return c.ok ? `Connected: ${c.model} replied “${c.reply}” in ${c.ms} ms.` : `Failed: ${c.reason}`;
    }
    if (path === '/api/providers/test') {
      const e = j.embeddings || {};
      return e.ok ? `Connected: ${e.dim}-dimension vectors in ${e.ms} ms.` : `Failed: ${e.reason}`;
    }
    if (path === '/api/embed') {
      return ok ? `Embedded ${j.embedded} new chunk(s) in ${j.seconds}s; ${j.total_vectors} vectors stored.`
                : `Failed: ${j.reason || j.detail}`;
    }
    if (!ok) return j.detail || 'Re-ingest failed.';
    let msg = `Done: ${j.added} added, ${j.updated} updated, ${j.unchanged} unchanged. ${j.total} bookmarks indexed.`;
    if (j.embeddings) msg += j.embeddings.ok ? ` ${j.embeddings.embedded} chunk(s) embedded.` : ` Embeddings skipped: ${j.embeddings.reason}`;
    return msg;
  };
  document.querySelectorAll('button[data-action]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const out = btn.parentElement.querySelector('[data-action-out]');
      const path = btn.dataset.action;
      const label = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Working…';
      const isTest = path.endsWith('/test');
      out.textContent = isTest ? 'Testing…' : 'This can take a minute the first time…';
      try {
        const res = await fetch(path, { method: 'POST', headers: { 'X-Requested-With': 'hindsight' } });
        const j = await res.json();
        out.textContent = describe(path, res.ok, j);
        if (res.ok && !isTest) setTimeout(() => location.reload(), 1500);
      } catch (err) {
        out.textContent = 'Failed: ' + err;
      } finally {
        btn.disabled = false;
        btn.textContent = label;
      }
    });
  });
})();
