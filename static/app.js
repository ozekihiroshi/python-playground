'use strict';

(() => {
    const state = {
        mode: 'demo',
        user: null,
        lang: 'ja',
        lessons: [],
        currentLessonId: '',
        currentMeta: null,
        cells: [],
        outputs: {},
        running: false,
        saveTimer: null,
    };

    const el = {
        backBtn: document.getElementById('btn-back-course'),
        modePill: document.getElementById('mode-pill'),
        btnRunAll: document.getElementById('btn-run-all'),
        btnDownload: document.getElementById('btn-download'),
        btnReset: document.getElementById('btn-reset'),
        btnAddCell: document.getElementById('btn-add-cell'),
        toggleSidebar: document.getElementById('toggle-sidebar'),
        sidebar: document.getElementById('sidebar'),
        lessonFilter: document.getElementById('lesson-filter'),
        lessonList: document.getElementById('lesson-list'),
        lessonLabel: document.getElementById('current-lesson-label'),
        saveIndicator: document.getElementById('save-indicator'),
        runStatus: document.getElementById('run-status'),
        stdin: document.getElementById('stdin-input'),
        cellsContainer: document.getElementById('cells-container'),
        langBtns: document.querySelectorAll('.lang-btn'),
    };

    const localKey = (lessonId) => `python-playground:v1:${lessonId}`;

    function escapeHtml(str) {
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function renderInlineMd(text) {
        let s = escapeHtml(text);
        s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
        s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
        s = s.replace(/\*([^*]+)\*/g, '<em>$1</em>');
        return s;
    }

    function renderMarkdown(md) {
        const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
        let html = '';
        let inCode = false;
        let codeLines = [];
        let inList = false;

        const closeList = () => {
            if (inList) {
                html += '</ul>';
                inList = false;
            }
        };

        for (const raw of lines) {
            if (raw.trim().startsWith('```')) {
                closeList();
                if (!inCode) {
                    inCode = true;
                    codeLines = [];
                } else {
                    html += `<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`;
                    inCode = false;
                }
                continue;
            }
            if (inCode) {
                codeLines.push(raw);
                continue;
            }
            const trimmed = raw.trim();
            if (!trimmed) {
                closeList();
                continue;
            }
            if (trimmed.startsWith('### ')) {
                closeList();
                html += `<h3>${renderInlineMd(trimmed.slice(4))}</h3>`;
            } else if (trimmed.startsWith('## ')) {
                closeList();
                html += `<h2>${renderInlineMd(trimmed.slice(3))}</h2>`;
            } else if (trimmed.startsWith('# ')) {
                closeList();
                html += `<h1>${renderInlineMd(trimmed.slice(2))}</h1>`;
            } else if (trimmed.startsWith('> ')) {
                closeList();
                html += `<blockquote>${renderInlineMd(trimmed.slice(2))}</blockquote>`;
            } else if (/^[-*]\s+/.test(trimmed)) {
                if (!inList) {
                    html += '<ul>';
                    inList = true;
                }
                html += `<li>${renderInlineMd(trimmed.replace(/^[-*]\s+/, ''))}</li>`;
            } else {
                closeList();
                html += `<p>${renderInlineMd(trimmed)}</p>`;
            }
        }
        closeList();
        if (inCode) {
            html += `<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`;
        }
        return html;
    }

    function setRunStatus(text, cls) {
        el.runStatus.textContent = text;
        el.runStatus.className = 'run-status' + (cls ? ' ' + cls : '');
    }

    function setSaveNote(text) {
        el.saveIndicator.textContent = text;
    }

    function autoSize(textarea) {
        textarea.style.height = 'auto';
        textarea.style.height = Math.max(68, textarea.scrollHeight + 4) + 'px';
    }

    function updateLangButtons() {
        el.langBtns.forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.lang === state.lang);
        });
    }

    function renderLessonList() {
        const q = el.lessonFilter.value.trim().toLowerCase();
        const groups = new Map();
        for (const lesson of state.lessons) {
            if (lesson.lang !== state.lang) continue;
            const hay = `${lesson.title} ${lesson.filename} ${lesson.chapter_label}`.toLowerCase();
            if (q && !hay.includes(q)) continue;
            if (!groups.has(lesson.chapter_label)) groups.set(lesson.chapter_label, []);
            groups.get(lesson.chapter_label).push(lesson);
        }

        el.lessonList.replaceChildren();
        for (const [chapter, items] of groups.entries()) {
            const heading = document.createElement('div');
            heading.className = 'chapter-title';
            heading.textContent = chapter;
            el.lessonList.append(heading);

            for (const lesson of items) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'lesson-item' + (lesson.id === state.currentLessonId ? ' active' : '');
                btn.textContent = lesson.title;
                btn.addEventListener('click', () => {
                    el.sidebar.classList.remove('open');
                    loadLesson(lesson.id);
                });
                el.lessonList.append(btn);
            }
        }
    }

    function renderCells() {
        el.cellsContainer.replaceChildren();
        let codeIndex = 0;

        state.cells.forEach((cell, idx) => {
            if (cell.type === 'markdown') {
                const div = document.createElement('div');
                div.className = 'md-cell';
                div.innerHTML = renderMarkdown(cell.source);
                el.cellsContainer.append(div);
                return;
            }

            const myCodeIdx = codeIndex++;
            const out = state.outputs[cell.id];

            const card = document.createElement('section');
            card.className = 'code-cell' + (out && out.error ? ' has-error' : '');
            card.dataset.cellId = cell.id;

            const head = document.createElement('div');
            head.className = 'cell-head';

            const label = document.createElement('span');
            label.className = 'cell-label';
            label.textContent = `In [${myCodeIdx + 1}]` + (out ? ` (${out.elapsed_ms} ms)` : '');

            const actions = document.createElement('div');
            actions.className = 'cell-actions';

            const runBtn = document.createElement('button');
            runBtn.type = 'button';
            runBtn.className = 'btn primary tiny';
            runBtn.textContent = state.lang === 'en' ? '▶ Run' : '▶ 実行';
            runBtn.title = 'Ctrl+Enter / Shift+Enter';
            runBtn.disabled = state.running;
            runBtn.addEventListener('click', () => executeNotebook(myCodeIdx));

            const delBtn = document.createElement('button');
            delBtn.type = 'button';
            delBtn.className = 'btn tiny danger';
            delBtn.textContent = '×';
            delBtn.title = state.lang === 'en' ? 'Delete cell' : 'セルを削除';
            delBtn.disabled = state.cells.filter((c) => c.type === 'code').length <= 1;
            delBtn.addEventListener('click', () => {
                state.cells.splice(idx, 1);
                delete state.outputs[cell.id];
                renderCells();
                scheduleSave();
            });

            actions.append(runBtn, delBtn);
            head.append(label, actions);

            const textarea = document.createElement('textarea');
            textarea.className = 'code-input';
            textarea.spellcheck = false;
            textarea.autocapitalize = 'off';
            textarea.value = cell.source;
            textarea.addEventListener('input', () => {
                cell.source = textarea.value;
                autoSize(textarea);
                scheduleSave();
            });
            textarea.addEventListener('keydown', (e) => {
                if ((e.ctrlKey || e.metaKey || e.shiftKey) && e.key === 'Enter') {
                    e.preventDefault();
                    executeNotebook(myCodeIdx);
                    return;
                }
                if (e.key === 'Tab') {
                    e.preventDefault();
                    const s = textarea.selectionStart;
                    const end = textarea.selectionEnd;
                    textarea.value = textarea.value.slice(0, s) + '    ' + textarea.value.slice(end);
                    textarea.selectionStart = textarea.selectionEnd = s + 4;
                    cell.source = textarea.value;
                    scheduleSave();
                }
            });

            const outBox = document.createElement('div');
            outBox.className = 'cell-output';
            const hasOut = out && (out.stdout || out.stderr || out.expr || out.error || (out.images && out.images.length));
            outBox.hidden = !hasOut;

            if (hasOut) {
                if (out.stdout) {
                    const pre = document.createElement('pre');
                    pre.className = 'out-pre';
                    pre.textContent = out.stdout;
                    outBox.append(pre);
                }
                if (out.expr) {
                    const pre = document.createElement('pre');
                    pre.className = 'out-pre out-expr';
                    pre.textContent = out.expr;
                    outBox.append(pre);
                }
                if (out.images && out.images.length) {
                    for (const b64 of out.images) {
                        const wrap = document.createElement('div');
                        wrap.className = 'out-img-wrap';
                        const img = document.createElement('img');
                        img.src = 'data:image/png;base64,' + b64;
                        img.alt = 'matplotlib plot';
                        wrap.append(img);
                        outBox.append(wrap);
                    }
                }
                if (out.stderr) {
                    const pre = document.createElement('pre');
                    pre.className = 'out-pre out-err';
                    pre.textContent = out.stderr;
                    outBox.append(pre);
                }
                if (out.error) {
                    const pre = document.createElement('pre');
                    pre.className = 'out-pre out-err';
                    pre.textContent = out.error;
                    outBox.append(pre);
                }
            }

            card.append(head, textarea, outBox);
            el.cellsContainer.append(card);
            requestAnimationFrame(() => autoSize(textarea));
        });
    }

    async function persistCurrent() {
        if (!state.currentLessonId) return;
        if (state.mode === 'demo') {
            try {
                localStorage.setItem(localKey(state.currentLessonId), JSON.stringify(state.cells));
                setSaveNote(state.lang === 'en' ? 'Saved in browser' : 'ブラウザ保存済み');
            } catch {
                setSaveNote('');
            }
            return;
        }
        try {
            const resp = await fetch(`/api/lessons/${encodeURI(state.currentLessonId)}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ cells: state.cells }),
            });
            if (resp.ok) setSaveNote(state.lang === 'en' ? 'Saved on server' : 'サーバ保存済み');
        } catch {
            setSaveNote(state.lang === 'en' ? 'Save failed' : '保存に失敗');
        }
    }

    function scheduleSave() {
        setSaveNote(state.lang === 'en' ? 'Editing…' : '編集中…');
        clearTimeout(state.saveTimer);
        state.saveTimer = setTimeout(persistCurrent, 600);
    }

    async function loadLesson(lessonId) {
        const resp = await fetch(`/api/lessons/${encodeURI(lessonId)}`);
        if (!resp.ok) return;
        const data = await resp.json();
        state.currentLessonId = lessonId;
        state.currentMeta = data.meta;
        state.lang = data.meta.lang;
        state.cells = data.cells.map((c) => ({ ...c }));
        state.outputs = {};

        if (state.mode === 'demo') {
            try {
                const cached = localStorage.getItem(localKey(lessonId));
                if (cached) {
                    const parsed = JSON.parse(cached);
                    if (Array.isArray(parsed) && parsed.length > 0) {
                        state.cells = parsed;
                        setSaveNote(state.lang === 'en' ? 'Restored from browser' : 'ブラウザ保存を復元');
                    }
                } else {
                    setSaveNote(state.lang === 'en' ? 'Starter notebook' : '初期コード');
                }
            } catch {
                setSaveNote('');
            }
        } else {
            setSaveNote(data.has_saved ? 'サーバ保存を復元' : '初期コード');
        }

        el.lessonLabel.textContent = `${data.meta.chapter_label} / ${data.meta.title}`;
        const url = new URL(window.location.href);
        url.searchParams.set('lesson', lessonId);
        window.history.replaceState({}, '', url);
        updateLangButtons();
        renderLessonList();
        renderCells();
    }

    async function executeNotebook(runUpTo = null) {
        if (state.running) return;
        state.running = true;
        el.btnRunAll.disabled = true;
        setRunStatus(state.lang === 'en' ? 'Running in Python 3.12…' : 'Python 3.12 で実行中…', 'running');
        renderCells();

        try {
            const resp = await fetch('/api/run', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    lesson_id: state.currentLessonId,
                    cells: state.cells,
                    run_up_to: runUpTo,
                    stdin: el.stdin.value,
                }),
            });
            const data = await resp.json();
            if (!resp.ok) {
                setRunStatus(data.detail || 'Error', 'error');
            } else {
                for (const c of (data.cells || [])) {
                    state.outputs[c.id] = c;
                }
                if (data.status === 'ok') {
                    setRunStatus(`${state.lang === 'en' ? 'Completed' : '実行完了'} (${data.elapsed_ms} ms)`, 'ok');
                } else if (data.error) {
                    setRunStatus(data.error, 'error');
                } else {
                    setRunStatus(`${state.lang === 'en' ? 'Error' : 'エラーあり'} (${data.elapsed_ms} ms)`, 'error');
                }
            }
        } catch (err) {
            setRunStatus(`通信エラー: ${err.message}`, 'error');
        } finally {
            state.running = false;
            el.btnRunAll.disabled = false;
            renderCells();
        }
    }

    el.btnRunAll.addEventListener('click', () => executeNotebook(null));
    el.btnAddCell.addEventListener('click', () => {
        state.cells.push({
            id: `cell-${Date.now()}`,
            type: 'code',
            source: '',
        });
        renderCells();
        scheduleSave();
    });
    el.btnReset.addEventListener('click', async () => {
        const msg = state.lang === 'en'
            ? 'Reset this notebook to starter code?'
            : 'この単元を初期コードへ戻しますか？（編集内容は消えます）';
        if (!confirm(msg)) return;
        if (state.mode === 'demo') {
            try { localStorage.removeItem(localKey(state.currentLessonId)); } catch {}
        }
        const resp = await fetch(`/api/lessons/${encodeURI(state.currentLessonId)}/reset`, { method: 'POST' });
        if (resp.ok) {
            const data = await resp.json();
            state.cells = data.cells.map((c) => ({ ...c }));
            state.outputs = {};
            renderCells();
            setSaveNote(state.lang === 'en' ? 'Reset to starter' : '初期コードへ戻しました');
        }
    });
    el.btnDownload.addEventListener('click', async () => {
        const resp = await fetch('/api/download-ipynb', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ lesson_id: state.currentLessonId, cells: state.cells }),
        });
        if (!resp.ok) return;
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        const base = state.currentLessonId.split('/').pop() || 'notebook';
        a.download = base.endsWith('.ipynb') ? base : `${base}.ipynb`;
        a.click();
        URL.revokeObjectURL(url);
    });

    el.langBtns.forEach((btn) => {
        btn.addEventListener('click', () => {
            const nextLang = btn.dataset.lang;
            if (nextLang === state.lang) return;
            state.lang = nextLang;
            updateLangButtons();
            renderLessonList();
            if (state.currentMeta) {
                const sibling = `${nextLang}/${state.currentMeta.filename}`;
                if (state.lessons.some((l) => l.id === sibling)) {
                    loadLesson(sibling);
                }
            }
        });
    });

    el.lessonFilter.addEventListener('input', renderLessonList);
    el.toggleSidebar.addEventListener('click', () => el.sidebar.classList.toggle('open'));

    async function init() {
        const params = new URLSearchParams(window.location.search);
        const rawReturn = params.get('return') || '';
        const storedReturn = (() => {
            try { return sessionStorage.getItem('python-playground:return-url') || ''; } catch { return ''; }
        })();
        const candidate = rawReturn || storedReturn;
        if (el.backBtn) {
            if (candidate && candidate.startsWith('https://moodle.ceri.link/') && candidate !== 'https://moodle.ceri.link/') {
                el.backBtn.href = candidate;
                try { sessionStorage.setItem('python-playground:return-url', candidate); } catch {}
            } else {
                el.backBtn.href = 'https://moodle.ceri.link/course/view.php?id=6';
            }
        }

        const lessonParam = params.get('lesson') || '';
        const langParam = params.get('lang') || '';
        const resp = await fetch(`/api/bootstrap?lesson=${encodeURIComponent(lessonParam)}&lang=${encodeURIComponent(langParam)}`);
        if (!resp.ok) {
            setRunStatus('アクセスできませんでした', 'error');
            return;
        }
        const data = await resp.json();
        state.mode = data.mode;
        state.user = data.user;
        state.lessons = data.lessons;
        state.lang = data.initial_lang || 'ja';

        if (state.mode === 'lti' && state.user) {
            el.modePill.textContent = `Moodle連携: ${state.user.name}（サーバ保存）`;
            el.modePill.classList.add('is-lti');
        } else {
            el.modePill.textContent = state.lang === 'en'
                ? 'Guest Mode (Browser Save)'
                : 'ゲスト体験モード（ブラウザ保存）';
        }
        await loadLesson(data.initial_lesson);
    }

    init();
})();
