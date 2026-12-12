// Brainnova Studio pages: theme toggle, filters, details sheet,
// tester checklist, share and QR. No dependencies (qr.js is optional).
(() => {
	'use strict';
	const $ = (s, r = document) => r.querySelector(s);
	const $$ = (s, r = document) => [...r.querySelectorAll(s)];
	const platform = document.documentElement.dataset.platform || 'other';
	const games = window.BN_GAMES || [];
	const studio = window.BN_STUDIO || {};
	const store = {
		get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (_) { return d; } },
		set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { /* private mode */ } },
	};

	// ------------------------------------------------------------ nav
	const nav = $('[data-nav]');
	const onScroll = () => nav && nav.classList.toggle('is-scrolled', scrollY > 8);
	addEventListener('scroll', onScroll, { passive: true });
	onScroll();

	function toast(text) {
		let t = $('.toast');
		if (!t) { t = document.createElement('div'); t.className = 'toast'; t.setAttribute('role', 'status'); document.body.append(t); }
		t.textContent = text;
		t.classList.add('is-on');
		clearTimeout(t._h);
		t._h = setTimeout(() => t.classList.remove('is-on'), 2200);
	}

	const menu = $('[data-menu]');
	if (menu) {
		function expand(open) {
			menu.setAttribute('aria-expanded', String(open));
			nav.classList.toggle('is-open', open);
		}
		menu.addEventListener('click', () => {
			const open = !nav.classList.contains('is-open');
			expand(open);
			if (open) $('.nav-links a', nav).focus({ preventScroll: true });
		});
		document.addEventListener('click', (event) => {
			if (!menu.contains(event.target)) expand(false);
		});
		document.addEventListener('keydown', (event) => {
			if (event.key === 'Escape' && nav.classList.contains('is-open')) {
				expand(false);
				menu.focus();
			}
		});
		nav.addEventListener('focusout', (event) => {
			if (!nav.contains(event.relatedTarget)) expand(false);
		});
	}

	// ------------------------------------------------------------ theme
	const root = document.documentElement;
	const toggle = $('[data-theme-toggle]');
	const themeColor = $('meta[name="theme-color"]');
	function paintTheme() {
		const dark = root.dataset.theme === 'dark';
		toggle.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
		themeColor.content = getComputedStyle(root).getPropertyValue('--bg').trim();
	}
	toggle.addEventListener('click', () => {
		root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
		try { localStorage.setItem('bn-theme', root.dataset.theme); } catch (_) { /* private mode */ }
		paintTheme();
	});
	paintTheme();

	// ------------------------------------------------------------ warm the game engine
	// Every browser game shares one engine. While the visitor looks around, the
	// service worker quietly downloads and keeps it, so "Play in browser" then only
	// needs the game's own small pack. Not on Android (no browser play there) and
	// not when the visitor asked to save data.
	const conn = navigator.connection || {};
	if (window.BN_WARM && window.BN_WARM.length && platform !== 'android' && 'serviceWorker' in navigator
		&& !conn.saveData && !/(^|-)2g$/.test(conn.effectiveType || '')) {
		addEventListener('load', () => setTimeout(() => {
			navigator.serviceWorker.register(window.BN_SW || '/BrainnovaStudio/sw.js', { scope: '/BrainnovaStudio/' })
				.then(() => navigator.serviceWorker.ready)
				.then((reg) => reg.active && reg.active.postMessage({ warm: window.BN_WARM }))
				.catch(() => {});
		}, 2500));
	}

	// ------------------------------------------------------------ game library
	const finder = $('[data-finder]');
	if (finder) {
		const sections = $$('.showcase');
		const tabs = $$('.game-index a');
		const search = $('input', finder);
		const filters = $$('[data-filter]', finder);
		const results = $$('.results a', finder);
		const empty = $('[role="status"]', finder);
		const surprise = $('[data-surprise]', finder);

		// Keep the index in sync for anchor navigation and manual scrolling.
		let current = -1;
		function markActive() {
			const threshold = innerHeight * .46;
			let active = 0;
			sections.forEach((section, i) => {
				const bounds = section.getBoundingClientRect();
				if (bounds.top <= threshold) active = i;
				if (bounds.top < innerHeight * .93) section.classList.add('in-view');
			});
			if (current === active) return;
			tabs[current]?.removeAttribute('aria-current');
			tabs[active].setAttribute('aria-current', 'location');
			current = active;
		}
		markActive();
		addEventListener('scroll', markActive, { passive: true });
		addEventListener('resize', markActive);

		function filterGames() {
			const term = search.value.toLowerCase().trim();
			const filter = $('[aria-pressed="true"]', finder).dataset.filter;
			for (const result of results) {
				const matches = $('strong', result).textContent.toLowerCase().includes(term);
				result.hidden = !matches || (filter !== 'all' && result.dataset.status !== filter);
			}
			empty.hidden = results.some((item) => !item.hidden);
		}
		filters.forEach((chip) => chip.addEventListener('click', () => {
			filters.forEach((item) => item.setAttribute('aria-pressed', String(item === chip)));
			filterGames();
		}));
		search.addEventListener('input', filterGames);
		search.addEventListener('keydown', (event) => {
			if (event.key === 'Enter') results.find((item) => !item.hidden)?.click();
		});
		function openSearch() {
			search.value = '';
			filters[0].click();
			finder.showModal();
			search.focus();
		}
		$('[data-search]').addEventListener('click', openSearch);
		document.addEventListener('keydown', (event) => {
			if (event.key === '/' && !$('dialog[open]') && !event.ctrlKey && !event.metaKey && !event.altKey) {
				event.preventDefault();
				openSearch();
			}
		});
		finder.addEventListener('click', (event) => {
			if (event.target === finder || event.target.closest('[data-close-search], .results a')) finder.close();
		});

		const choices = sections.map((section) => $$('.play-options a', section)
			.find((link) => getComputedStyle(link).display !== 'none')).filter(Boolean);
		surprise.hidden = !choices.length;
		surprise.addEventListener('click', () => {
			location.assign(choices[Math.floor(Math.random() * choices.length)].href);
		});
	}

	// ------------------------------------------------------------ details sheet
	const sheet = $('[data-sheet]');
	const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
	const nice = (s) => (s ? new Date(s + 'T00:00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '');

	let returnHash = '';
	function openDetails(slug, opener) {
		const g = games.find((x) => x.slug === slug);
		if (!g || !sheet) return;
		const step = { development: 0, 'closed-testing': 1, published: 2 }[g.status];
		const stage = (i, title, date, idle) => `<li class="${i < step ? 'done' : i === step ? 'now done' : ''}"><b>${title}</b><span>${date ? esc(nice(date)) : esc(idle)}</span></li>`;
		const shots = g.shots.map((url, i) => `<a href="${esc(url)}"><img src="${esc(url)}" alt="${esc(g.name)} screenshot ${i + 1}" loading="lazy"></a>`).join('');
		const actions = opener && opener.closest('.game') ? $('.play-options', opener.closest('.game')).cloneNode(true) : null;
		if (actions) actions.querySelector('[data-details]')?.remove();
		const live = g.status !== 'development' || g.web_release;
		$('[data-sheet-body]', sheet).innerHTML = `
			<div class="sheet-hero">
				<img src="${esc(g.links.icon)}" alt="">
				<div><h2 id="sheet-title">${esc(g.name)}</h2><p>${esc(g.tagline)}</p></div>
				<button class="sheet-close" type="button" aria-label="Close" data-close>×</button></div>
			<div class="sheet-content">
				<div data-sheet-actions></div>
				<p>${esc(g.blurb)}</p>
				<ul class="facts">${g.facts.map((fact) => `<li>${esc(fact)}</li>`).join('')}</ul>
				${shots ? `<div><h3>Look inside</h3><div class="shots" data-gallery>${shots}</div></div>` : ''}
				<div><h3>Journey</h3><ol class="journey" style="--p:0">
					${stage(0, 'Started', g.dates.started, '')}
					${stage(1, 'Closed testing', g.dates.testing, step >= 1 ? 'Now' : 'Next')}
					${stage(2, 'Google Play', g.dates.published, 'Soon')}
				</ol></div>
				<div><h3>How to play</h3><p>${esc(g.hint)}</p></div>
				${live ? `<nav class="sheet-links" aria-label="${esc(g.name)} links"><a href="${esc(g.links.page)}">More about ${esc(g.name)}</a><a href="${esc(g.links.help)}">How to play</a><a href="${esc(g.links.privacy)}">Privacy</a></nav>` : ''}
			</div>`;
		if (actions) $('[data-sheet-actions]', sheet).append(actions);
		returnHash = location.hash.startsWith('#show-') ? location.hash : '';
		sheet.showModal();
		sheet.scrollTop = 0;
		requestAnimationFrame(() => requestAnimationFrame(() => $('.journey', sheet).style.setProperty('--p', String(step / 2))));
		history.replaceState(null, '', '#' + slug);
	}
	if (sheet) {
		document.addEventListener('click', (ev) => {
			const b = ev.target.closest('[data-details]');
			if (b) openDetails(b.dataset.details, b);
			if (ev.target.closest('[data-close]')) sheet.close();
		});
		sheet.addEventListener('click', (ev) => { if (ev.target === sheet) sheet.close(); });
		sheet.addEventListener('close', () => history.replaceState(null, '', location.pathname + location.search + returnHash));
		const deep = location.hash.slice(1);
		if (deep && games.some((g) => g.slug === deep)) {
			const btn = $(`[data-details="${CSS.escape(deep)}"]`);
			openDetails(deep, btn);
		}
	}

	// Both the game page and its quick preview use the same screenshot viewer.
	const viewer = $('[data-viewer]');
	if (viewer) {
		const image = $('img', viewer);
		let slides = [];
		let index = 0;
		function showSlide(position) {
			index = (position + slides.length) % slides.length;
			image.src = slides[index].src;
			image.alt = slides[index].alt;
			$('span', viewer).textContent = `${index + 1} of ${slides.length}`;
		}
		document.addEventListener('click', (event) => {
			const link = event.target.closest('[data-gallery] a');
			if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
			event.preventDefault();
			slides = $$('img', link.closest('[data-gallery]'));
			showSlide(slides.indexOf($('img', link)));
			viewer.showModal();
		});
		$('[data-prev]', viewer).addEventListener('click', () => showSlide(index - 1));
		$('[data-next]', viewer).addEventListener('click', () => showSlide(index + 1));
		viewer.addEventListener('keydown', (event) => {
			if (event.key === 'ArrowRight') showSlide(index + 1);
			if (event.key === 'ArrowLeft') showSlide(index - 1);
		});
		viewer.addEventListener('click', (event) => {
			if (event.target === viewer || event.target.closest('[data-dismiss]')) viewer.close();
		});
	}

	// ------------------------------------------------------------ tester steps
	$$('[data-steps]').forEach((list) => {
		const key = 'bn-steps-' + list.dataset.steps;
		const saved = store.get(key, []);
		const steps = $$('input[data-step]', list);
		const bar = $('[data-progress]', list);
		const txt = $('[data-progress-text]', list);
		function paint() {
			const done = steps.filter((step) => step.checked).map((step) => step.dataset.step);
			bar.style.width = `${done.length / steps.length * 100}%`;
			txt.textContent = done.length === steps.length ? 'All set. Thank you for testing!' : `${done.length} of ${steps.length} done`;
			return done;
		}
		steps.forEach((step) => { step.checked = Array.isArray(saved) && saved.includes(step.dataset.step); });
		list.addEventListener('change', () => store.set(key, paint()));
		paint();
	});

	// ------------------------------------------------------------ share + QR
	$$('[data-share]').forEach((b) => b.addEventListener('click', async () => {
		const url = ($('[data-invite]') || {}).value || location.href;
		const data = { title: b.dataset.title, text: b.dataset.text, url };
		try {
			if (navigator.share) { await navigator.share(data); return; }
			await navigator.clipboard.writeText(url);
			toast('Link copied');
		} catch (err) {
			if (err.name === 'AbortError') return;
			$('[data-invite]')?.select();
			toast('Select and copy the invite link');
		}
	}));
	$$('[data-invite]').forEach((i) => i.addEventListener('focus', () => i.select()));

	function drawQR() {
		$$('[data-qr]').forEach((box) => {
			const holder = $('[data-qr-box]', box);
			if (!holder || holder.firstChild || typeof window.qrcode !== 'function') return;
			const q = window.qrcode(0, 'M');
			q.addData(box.dataset.qr);
			q.make();
			holder.innerHTML = q.createSvgTag({ cellSize: 4, margin: 16, scalable: true });
			box.hidden = false;
		});
	}
	if ($('[data-qr]') && platform !== 'android') {
		if (typeof window.qrcode === 'function') drawQR();
		else {
			const s = document.createElement('script');
			s.src = (studio.base || '/BrainnovaStudio') + '/assets/qr.js';
			s.onload = drawQR;
			document.head.append(s);
		}
	}

})();
