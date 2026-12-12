// The release site replaces the previous APK on each upload. Keep a working
// static link in the HTML, and follow its version manifest when available.
document.querySelectorAll('[data-release]').forEach(async (link) => {
    try {
        const url = new URL(link.dataset.release, location.href);
        if (url.origin !== location.origin || link.origin !== location.origin) return;
        const response = await fetch(url, { cache: 'no-cache' });
        if (!response.ok) return;
        const { apk, version } = await response.json();
        if (!/^[\w.-]+\.apk$/i.test(apk) || !/^\d+\.\d+\.\d+$/.test(version)) return;
        const file = new URL(apk, url);
        link.href = file.href;
        const label = link.querySelector('small');
        if (label) label.textContent = 'Android · v' + version;
    } catch (_) { /* Offline or local preview. Use the built-in link. */ }
});

// A short, standalone sample. No device permissions or app minutes involved.
document.querySelectorAll('[data-memory]').forEach((game) => {
    const shapes = {
        star: '<path d="M46 12Q50 3 55 12L65 32 87 35Q97 37 90 44L74 60 78 82Q80 92 70 87L50 77 30 87Q20 92 22 82L26 60 10 44Q3 37 13 35L35 32Z"/>',
        heart: '<path d="M50 87C43 87 8 59 8 36C8 13 36 5 50 25C64 5 92 13 92 36C92 59 57 87 50 87"/>',
        flower: '<path d="M38 21C38 2 62 2 62 21C75 7 93 25 79 38C98 38 98 62 79 62C93 75 75 93 62 79C62 98 38 98 38 79C25 93 7 75 21 62C2 62 2 38 21 38C7 25 25 7 38 21"/><circle cx="50" cy="50" r="12" fill="#fff1b0"/>',
    };
    const board = game.querySelector('.tiles');
    const status = game.querySelector('[role="status"]');
    const reset = game.querySelector('[data-shuffle]');
    const count = Object.keys(shapes).length;
    let first, timer, preview, pairs, turns;

    function shuffle(items) {
        for (let i = items.length - 1; i > 0; i--) {
            const j = Math.floor(Math.random() * (i + 1));
            [items[i], items[j]] = [items[j], items[i]];
        }
        return items;
    }
    function flip(tile, open) {
        tile.classList.toggle('open', open);
        const name = open ? tile.dataset.shape : 'face down';
        tile.setAttribute('aria-label', 'Tile ' + tile.dataset.tile + ', ' + name);
    }
    function start() {
        clearTimeout(timer);
        timer = first = null;
        pairs = turns = 0;
        preview = true;
        board.replaceChildren();
        status.textContent = 'Pick a tile to start. Find all three pairs.';
        const shown = shuffle(Object.keys(shapes));
        const hidden = shuffle(Object.keys(shapes));
        for (let i = 0; i < count * 2; i++) {
            const shape = i % 2 ? hidden.pop() : shown.pop();
            const tile = document.createElement('button');
            tile.type = 'button';
            tile.dataset.shape = shape;
            tile.dataset.tile = i + 1;
            tile.innerHTML = '<span aria-hidden="true"><b>?</b><i><svg viewBox="0 0 100 100">' + shapes[shape] + '</svg></i></span>';
            flip(tile, i % 2 === 0);
            board.append(tile);
        }
    }
    function turn(tile) {
        if (timer || tile === first || tile.hasAttribute('aria-disabled')) return;
        if (preview) {
            for (const other of board.children) if (other !== tile) flip(other, false);
            preview = false;
        }
        flip(tile, true);
        if (!first) {
            first = tile;
            status.textContent = 'Find the matching ' + tile.dataset.shape + '.';
            return;
        }
        turns++;
        const previous = first;
        first = null;
        if (previous.dataset.shape !== tile.dataset.shape) {
            status.textContent = 'Try again. ' + pairs + ' of 3 pairs found.';
            timer = setTimeout(() => {
                flip(previous, false);
                flip(tile, false);
                timer = null;
            }, 850);
            return;
        }
        for (const match of [previous, tile]) {
            match.setAttribute('aria-disabled', 'true');
            match.setAttribute('aria-label', match.getAttribute('aria-label') + ', matched');
        }
        pairs++;
        status.textContent = pairs === count ? 'All pairs found in ' + turns + ' moves! ' : pairs + ' of 3 pairs found.';
        if (pairs === count) {
            const again = document.createElement('button');
            again.type = 'button';
            again.textContent = 'Play again';
            again.addEventListener('click', () => { start(); board.firstElementChild.focus(); });
            status.append(again);
        }
    }
    board.addEventListener('click', (event) => {
        const tile = event.target.closest('button');
        if (tile) turn(tile);
    });
    reset.addEventListener('click', start);
    start();
    game.hidden = false;
});
