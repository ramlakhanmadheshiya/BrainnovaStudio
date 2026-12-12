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
		themeColor.content = getComputedStyle(document.body).getPropertyValue('--sky').trim()
			|| getComputedStyle(root).getPropertyValue('--bg').trim();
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
	const grid = $('[data-grid]');
	if (grid) {
		const cards = $$('.game', grid);
		const early = $('[data-early]', grid);
		const filters = $$('[data-filter]');
		filters.forEach((chip) => chip.addEventListener('click', () => {
			const filter = chip.dataset.filter;
			filters.forEach((button) => button.setAttribute('aria-pressed', String(button === chip)));
			cards.forEach((card) => {
				card.hidden = filter !== 'all' && card.dataset.status !== filter;
			});
			if (early) early.hidden = filter !== 'all' && filter !== 'closed-testing';
		}));

		// Choose from the same play options the visitor sees on each card.
		const surprise = $('[data-surprise]');
		const choices = cards.map((card) =>
			$$('.play-options a', card).find((link) =>
				link.classList.contains('web-only') && getComputedStyle(link).display !== 'none')
			|| $('.play-options a:not(.web-only)', card)
		).filter(Boolean);
		surprise.hidden = !choices.length;
		surprise.addEventListener('click', () => {
			location.assign(choices[Math.floor(Math.random() * choices.length)].href);
		});

		const cat = $('[data-pet]');
		cat.addEventListener('click', () => {
			if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
				toast('Purr…');
				return;
			}
			for (const drift of [-40, 0, 40]) {
				const heart = $('svg', cat).cloneNode(true);
				heart.classList.add('pop');
				heart.style.setProperty('--drift', drift + 'px');
				heart.addEventListener('animationend', () => heart.remove(), { once: true });
				cat.append(heart);
			}
		});

		// Short, user-triggered chimes. Nothing plays until sound is enabled.
		const sound = $('[data-sound]');
		let audio;
		let enabled = store.get('bn-sound', false);
		function paintSound() {
			sound.setAttribute('aria-pressed', String(enabled));
			sound.title = enabled ? 'Turn sound off' : 'Turn sound on';
		}
		sound.hidden = !window.AudioContext;
		sound.addEventListener('click', () => {
			enabled = !enabled;
			store.set('bn-sound', enabled);
			paintSound();
		});
		paintSound();
		document.addEventListener('click', (event) => {
			if (!enabled || sound.hidden || !event.target.closest('button, a')) return;
			audio ??= new AudioContext();
			if (audio.state === 'suspended') audio.resume();
			const notes = cat.contains(event.target) ? [523, 659, 784, 1047] : [659, 988];
			notes.forEach((frequency, i) => {
				const tone = audio.createOscillator();
				const volume = audio.createGain();
				const time = audio.currentTime + i * .065;
				tone.type = 'triangle';
				tone.frequency.value = frequency;
				volume.gain.setValueAtTime(.065, time);
				volume.gain.exponentialRampToValueAtTime(.0001, time + .19);
				tone.connect(volume).connect(audio.destination);
				tone.start(time);
				tone.stop(time + .2);
			});
		});
	}

	// ------------------------------------------------------------ details sheet
	const sheet = $('[data-sheet]');
	const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
	const nice = (s) => (s ? new Date(s + 'T00:00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '');

	function openDetails(slug, opener) {
		const g = games.find((x) => x.slug === slug);
		if (!g || !sheet) return;
		const step = { development: 0, 'closed-testing': 1, published: 2 }[g.status];
		const stage = (i, title, date, idle) => `<li class="${i < step ? 'done' : i === step ? 'now done' : ''}"><b>${title}</b><span>${date ? esc(nice(date)) : esc(idle)}</span></li>`;
		const shots = g.shots.map((url, i) => `<a href="${esc(url)}"><img src="${esc(url)}" alt="${esc(g.name)} screenshot ${i + 1}" loading="lazy"></a>`).join('');
		const actions = opener && opener.closest('.game') ? $('.actions', opener.closest('.game')).cloneNode(true) : null;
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
		sheet.addEventListener('close', () => history.replaceState(null, '', location.pathname + location.search));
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
		const done = new Set(store.get(key, []));
		const steps = $$('.step', list);
		const paint = () => {
			steps.forEach((s) => s.classList.toggle('is-done', done.has(s.dataset.step)));
			const bar = $('[data-progress]');
			const txt = $('[data-progress-text]');
			if (bar) bar.style.width = `${(done.size / steps.length) * 100}%`;
			if (txt) txt.textContent = done.size === steps.length ? 'All set. Thank you for testing!' : `${done.size} of ${steps.length} done`;
		};
		steps.forEach((s) => $('[data-done]', s)?.addEventListener('click', () => {
			done.add(s.dataset.step);
			store.set(key, [...done]);
			setTimeout(paint, 400);
		}));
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
		} catch (_) { /* cancelled */ }
	}));
	$$('[data-invite]').forEach((i) => i.addEventListener('focus', () => i.select()));

	function drawQR() {
		$$('[data-qr]').forEach((box) => {
			const holder = $('[data-qr-box]', box);
			if (!holder || holder.firstChild || typeof window.qrcode !== 'function') return;
			const q = window.qrcode(0, 'M');
			q.addData(box.dataset.qr);
			q.make();
			holder.innerHTML = q.createSvgTag({ cellSize: 4, margin: 0, scalable: true });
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
