// Optional DOM integration check. No browser, server, build step or media upload.
// npm install --prefix /tmp/youtube-ready-ux-check --no-save linkedom@0.18.15
// NODE_PATH=/tmp/youtube-ready-ux-check/node_modules node tests/test_thumbnail_studio_ui.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { parseHTML } = require('linkedom');

const root = path.resolve(__dirname, '..');
const { window } = parseHTML(fs.readFileSync(path.join(root, 'src/youtube_ready/web/static/index.html'), 'utf8'));
const { document } = window;
let focused = document.body;
Object.defineProperty(document, 'activeElement', { get: () => focused });
window.HTMLElement.prototype.focus = function () { focused = this; };
window.HTMLElement.prototype.scrollIntoView = function () {};
let pkg;
const requests = [];
const fetch = async (url, options = {}) => {
  requests.push({ url, options });
  if (options.method === 'PUT' && /thumbnail-variants\/v1$/.test(url)) {
    const updates = JSON.parse(options.body);
    Object.assign(pkg.variants[0], updates);
    if (updates.preset) {
      pkg.variants[0].design.preset = updates.preset;
      pkg.variants[0].design.background_mode = updates.preset === 'cutout_blur' ? 'blur' : 'photo';
    }
    if (updates.overlay_text) pkg.variants[0].design_checks = pkg.variants[0].design_checks.filter(check => check.key !== 'legibility');
    return { ok: true, json: async () => pkg };
  }
  if (url === '/api/backgrounds' && !options.method) return { ok: true, json: async () => ({ backgrounds: [{ name: 'Studio wall', filename: 'Studio-wall--a1b2c3.jpg' }] }) };
  if (url.startsWith('/api/backgrounds/') && options.method === 'DELETE') return { ok: true, json: async () => ({ backgrounds: [] }) };
  if (url.endsWith('/template-previews')) return { ok: true, json: async () => ({ previews: [{ preset: 'natural', label: 'Strong photograph', filename: 'template-previews/v1-natural-x-320.jpg' }] }) };
  if (url.endsWith('/nearby-frames')) return { ok: true, json: async () => ({ frames: [
    { offset: -0.5, timestamp: 9.5, filename: 'burst/a.jpg', score: .5, best: false, has_face: true },
    { offset: 0.5, timestamp: 10.5, filename: 'burst/b.jpg', score: .9, best: true, has_face: true, eyes_visible: true } ] }) };
  if (url.endsWith('/nearby-frames/use')) { pkg.variants[0].frame_filename = JSON.parse(options.body).filename; return { ok: true, json: async () => pkg }; }
  if (url.includes('/activity')) return { ok: true, json: async () => ({ active: false }) };
  return { ok: true, json: async () => ({ models: [], sessions: [], fonts: [], corrections: [] }) };
};
const context = vm.createContext({ window, document, navigator: { clipboard: { writeText: async () => {} } },
  fetch, console, AbortController, Event: window.Event, CustomEvent: window.CustomEvent, URL, URLSearchParams, FormData, Blob, setTimeout, clearTimeout, setInterval, clearInterval,
  requestAnimationFrame: callback => callback(), confirm: () => false });
let script = fs.readFileSync(path.join(root, 'src/youtube_ready/web/static/app.js'), 'utf8');
script = script.replace(/\}\)\(\);\s*$/, `
  window.__studioTest = {
    mount(packageData, waiting = false) { currentJobId = 'ux'; currentThumbnailVariants = packageData; isAwaitingRender = waiting; renderThumbnailStudio(); },
    save: saveVariantEdit, render: renderThumbnailStudio, review: buildDesignReview, activity: withStudioActivity,
    activePanel: () => activeStudioPanel,
  };
})();`);
vm.runInContext(script, context, { filename: 'app.js' });
const api = window.__studioTest;
const keyEvent = init => Object.assign(new window.Event('keydown', { bubbles: true }), init);
const tick = () => new Promise(resolve => setImmediate(resolve));
const visiblePanel = () => [...document.querySelectorAll('.studio-tool-panel')].filter(panel => !panel.hidden);
const makePackage = () => ({ experiment_mode: 'thumbnail_only', source: 'heuristic', uploaded_assets: [], frames: [],
  variants: [{ variant_id: 'v1', strategy: 'search', title: 'A truthful guitar review', overlay_text: '',
    rendered_filename: 'variant-search.jpg', frame_filename: 'frame.jpg', frame_timestamp: 0,
    focal_x: .5, focal_y: .5, text: { position: 'bottom' }, style_intent: 'balanced', warnings: [], history: [],
    available_presets: ['natural', 'cutout_blur', 'editorial', 'focus'],
    design: { preset: 'natural', background_mode: 'photo', background: '#151923', accent: '#ffdb45', text_color: '#ffffff',
      text_case: 'original', text_style: 'outline', layers: [] },
    design_checks: [{ key: 'promise', status: 'review', detail: 'Confirm the promise.' },
      { key: 'legibility', status: 'review', detail: 'No overlay text.' }],
  }] });

(async () => {
  await tick(); await tick();
  pkg = makePackage(); api.mount(pkg);
  assert.equal(visiblePanel().length, 1);
  assert.equal(visiblePanel()[0].id, 'studio-panel-picture');
  assert.equal(document.querySelectorAll('.studio-panel-tabs [role=tab]').length, 0);
  pkg.frames=[{filename:'new-frame.jpg',timestamp:10}]; api.render();
  document.getElementById('studio-layer-select-photo').click(); await tick();
  document.querySelector('.studio-frame').click(); await tick(); await tick();
  const pictureUpdate=JSON.parse(requests.findLast(item => item.options.method === 'PUT').options.body);
  assert.equal(pictureUpdate.frame_filename,'new-frame.jpg');
  assert.equal(pictureUpdate.apply_frame_to_all,true,'picture picker updates all three options');
  document.getElementById('studio-layer-select-headline').click(); await tick();
  const headline = document.getElementById('studio-overlay-v1');
  headline.value = 'A clearer headline';
  headline.dispatchEvent(new window.Event('change'));
  document.getElementById('studio-command-style').click(); await tick();
  assert.equal(pkg.variants[0].overlay_text, 'A clearer headline', 'tab switches must wait for text autosave');
  assert.equal(visiblePanel()[0].id, 'studio-panel-style');
  assert.equal(document.querySelectorAll('.studio-layout-choice').length, 4);
  assert.equal(document.querySelector('.studio-layout-choice.selected').id, 'studio-layout-natural');
  await api.save('v1', { design: { ...pkg.variants[0].design, accent: '#ffaa11' } }, document.querySelector('.studio-status'));
  assert.equal(api.activePanel(), 'style');
  assert.equal(visiblePanel()[0].id, 'studio-panel-style');
  document.getElementById('studio-layout-cutout_blur').click(); await tick();
  assert.equal(JSON.parse(requests.findLast(item => item.options.method === 'PUT').options.body).preset, 'cutout_blur');
  document.getElementById('studio-layer-select-background').click(); await tick();
  assert.equal(document.querySelector('.studio-cutout-treatment'), null);
  assert.equal(document.querySelector('.studio-frame'), null);
  document.getElementById('studio-tool-cutout').click(); await tick();
  assert.equal(visiblePanel()[0].id, 'studio-panel-cutout');
  assert(document.getElementById('studio-cut-out-subject'), 'the Cutout tab is the one place to cut out the subject');
  document.getElementById('studio-command-finish').click(); await tick();
  assert.equal(visiblePanel()[0].id, 'studio-panel-finish');
  assert.equal(document.querySelector('.studio-real-issues'), null, 'generic reminders must not be warnings');
  pkg.variants[0].overlay_text = 'Readable headline';
  pkg.variants[0].design_checks.push({ key: 'overflow', status: 'review', detail: 'Text exceeds its region.' });
  api.render();
  assert.match(document.querySelector('.studio-real-issues').textContent, /Text exceeds/);
  assert.equal(document.getElementById('studio-command-finish').textContent, 'Check (1)');
  assert(!document.querySelector('.studio-real-issues').textContent.includes('Confirm the promise'));
  const activity = api.activity('Working', async () => {
    assert.equal(document.getElementById('studio-editor').inert, true);
    return true;
  });
  await activity;
  assert.equal(!!document.getElementById('studio-editor').inert, false);
  pkg = makePackage();
  pkg.variants[0].design.layers = [{ layer_id: 'product', role: 'product', visible: true, source_key: 'frame',
    source_crop: { x: .1, y: .1, width: .7, height: .8 }, fit: 'contain', cutout: true }];
  api.mount(pkg);
  document.getElementById('studio-layer-select-product').click(); await tick();
  assert.equal(visiblePanel()[0].id, 'studio-panel-layers');
  assert.equal(document.querySelector('.studio-layer-controls').tagName, 'SECTION');
  assert(document.getElementById('studio-fx-cutout-tools-product'), 'one way to reach the Cutout tools from a layer');
  const cropValue = edge => document.querySelector(`input[aria-label="product crop ${edge} percent"]`);
  assert.equal(Number(cropValue('left').value), 10);
  assert.equal(Number(cropValue('right').value), 20);
  cropValue('left').value = '10'; cropValue('top').value = '20';
  cropValue('right').value = '15'; cropValue('bottom').value = '5';
  cropValue('right').dispatchEvent(new window.Event('input'));
  await new Promise(resolve => setTimeout(resolve, 160));
  const cropPayload = JSON.parse(requests.findLast(item => item.options.method === 'PUT').options.body).design.layers[0].source_crop;
  assert.equal(cropPayload.x, .1); assert.equal(cropPayload.y, .2);
  assert(Math.abs(cropPayload.width - .75) < 1e-6); assert(Math.abs(cropPayload.height - .75) < 1e-6);
  const beforeInvalid = requests.filter(item => item.options.method === 'PUT').length;
  cropValue('left').value = '95'; cropValue('right').value = '95';
  cropValue('right').dispatchEvent(new window.Event('change')); await tick();
  assert.equal(requests.filter(item => item.options.method === 'PUT').length, beforeInvalid);
  assert.match(document.querySelector('#studio-editor .studio-status').textContent, /less than 100%/);
  pkg = makePackage(); pkg.variants[0].rendered_filename = null;
  api.mount(pkg, true);
  assert.equal(document.getElementById('studio-continue-render').textContent, 'Build all 3 previews');
  assert.equal(document.querySelector('.studio-action-bar a.primary-btn'), null, 'drafts must not offer a finished-image download');
  pkg.variants[0].frame_filename = null; api.mount(pkg, true);
  assert(document.querySelector('.studio-preview-empty'));
  assert.equal(document.getElementById('studio-zoom-v1'), null);
  pkg=makePackage(); api.mount(pkg);
  document.getElementById('studio-layer-select-background').click(); await tick();
  const brightness=document.querySelector('input[aria-label="Colour & light: Brightness"]');
  assert(brightness, 'independent image controls are available in Picture');
  brightness.value='1.25'; brightness.dispatchEvent(new window.Event('change')); await tick(); await tick();
  assert.equal(pkg.variants[0].design.background_adjustments.brightness,1.25);
  assert.equal(document.querySelector('input[aria-label="Colour & light: Brightness"]'), brightness, 'slider saves keep the same mounted control');
  assert.equal(document.querySelector('input[aria-label="Foreground and cutouts: Saturation"]'), null);
  pkg.variants[0].design.cutout_frame = true;
  document.getElementById('studio-layer-select-photo').click(); await tick();
  const saturation=document.querySelector('input[aria-label="Foreground and cutouts: Saturation"]');
  saturation.value='0'; saturation.dispatchEvent(new window.Event('change')); await tick(); await tick();
  assert.equal(pkg.variants[0].design.subject_adjustments.saturation,0);
  assert.equal(pkg.variants[0].design.background_adjustments.brightness,1.25,'foreground edit preserves background settings');
  // Undo/redo replays the inverse of each saved edit.
  pkg = makePackage(); api.mount(pkg);
  await api.save('v1', { overlay_text: 'First' }, document.querySelector('.studio-status'));
  await api.save('v1', { overlay_text: 'Second' }, document.querySelector('.studio-status'));
  document.getElementById('studio-undo').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].overlay_text, 'First');
  document.getElementById('studio-undo').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].overlay_text, '');
  assert.equal(document.getElementById('studio-redo').disabled, false);
  document.getElementById('studio-redo').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].overlay_text, 'First');
  // Keyboard: ⌘Z undoes when the studio is visible and focus is not in a field.
  document.getElementById('thumbnail-studio').hidden = false;
  document.dispatchEvent(keyEvent({ key: 'z', metaKey: true, bubbles: true }));
  await tick(); await tick();
  assert.equal(pkg.variants[0].overlay_text, '');

  // Clicking the canvas no longer re-crops; crop is an explicit mode.
  pkg = makePackage(); api.mount(pkg);
  assert.equal(document.getElementById('studio-zoom-v1'), null, 'crop controls stay hidden until Crop mode');
  const putsBefore = requests.filter(item => item.options.method === 'PUT').length;
  document.querySelector('.studio-preview').click(); await tick();
  assert.equal(requests.filter(item => item.options.method === 'PUT').length, putsBefore, 'a plain click must not crop');
  document.getElementById('studio-crop-toggle').click(); await tick();
  assert(document.getElementById('studio-zoom-v1'), 'crop mode shows zoom');
  document.dispatchEvent(keyEvent({ key: 'Escape', bubbles: true })); await tick();
  assert.equal(document.getElementById('studio-zoom-v1'), null, 'Esc leaves crop mode');

  // Layers list: reorder and hide from the list or with shortcuts.
  pkg = makePackage();
  const layer = (id) => ({ layer_id: id, role: id, visible: true, source_key: 'frame', fit: 'contain', cutout: false,
    bounds: { x: .1, y: .1, width: .3, height: .3 }, source_crop: { x: 0, y: 0, width: 1, height: 1 } });
  pkg.variants[0].design.layers = [layer('back'), layer('front')];
  api.mount(pkg);
  const rows = [...document.querySelectorAll('.studio-layer-row .studio-layer-name')].map(b => b.id);
  assert.deepEqual(rows.slice(0, 3), ['studio-layer-select-headline', 'studio-layer-select-front', 'studio-layer-select-back']);
  // Drag "back" onto "front" in the list (top-to-bottom) to bring it forward.
  const rowOf = id => document.getElementById(`studio-layer-select-${id}`).closest('.studio-layer-row');
  const dragEvent = type => Object.assign(new window.Event(type, { bubbles: true, cancelable: true }), { dataTransfer: null });
  rowOf('back').dispatchEvent(dragEvent('dragstart'));
  rowOf('front').dispatchEvent(dragEvent('dragover'));
  rowOf('front').dispatchEvent(dragEvent('drop')); await tick(); await tick();
  assert.deepEqual(pkg.variants[0].design.layers.map(l => l.layer_id), ['front', 'back']);
  document.getElementById('studio-layer-select-front').click(); await tick();
  document.dispatchEvent(keyEvent({ key: 'Delete', bubbles: true })); await tick(); await tick();
  assert.equal(pkg.variants[0].design.layers.find(l => l.layer_id === 'front').visible, false, 'Delete hides the selected layer');
  // Phase B: eight handles, snapping, inline text, emphasis, safe zones.
  window.HTMLElement.prototype.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 562.5 });
  const pointer = (type, x, y, extra = {}) => Object.assign(new window.Event(type, { bubbles: true }), { button: 0, clientX: x, clientY: y, pointerId: 1, ...extra });
  pkg = makePackage();
  pkg.variants[0].design.layers = [layer('solo')];
  api.mount(pkg);
  document.getElementById('studio-layer-select-solo').click(); await tick();
  assert.equal(document.querySelectorAll('.studio-transform-box .studio-handle').length, 8);
  const east = document.querySelector('.studio-handle[data-dir="e"]');
  // Drag the right edge from x=.4 to ~.495: it should snap to the canvas centre (.5).
  east.dispatchEvent(pointer('pointerdown', 400, 100));
  east.dispatchEvent(pointer('pointermove', 495, 100));
  assert(document.querySelector('.studio-guide-x'), 'a guide shows while snapped');
  east.dispatchEvent(pointer('pointerup', 495, 100)); await tick(); await tick();
  const solo = pkg.variants[0].design.layers[0].bounds;
  assert(Math.abs(solo.x + solo.width - .5) < 1e-9, `right edge snaps to centre, got ${solo.x + solo.width}`);
  assert.equal(solo.y, .1, 'east handle only changes width');
  assert.equal(document.querySelector('.studio-guide'), null, 'guides clear after the drag');

  pkg = makePackage(); pkg.variants[0].overlay_text = 'Only 99 dollars';
  pkg.variants[0].design.text_bounds = { x: .05, y: .05, width: .4, height: .3 };
  api.mount(pkg);
  document.getElementById('studio-layer-select-headline').click(); await tick();
  const textBox = document.querySelector('.studio-transform-box.is-text');
  textBox.dispatchEvent(pointer('pointerdown', 100, 100));
  textBox.dispatchEvent(pointer('pointerup', 100, 100));
  const inline = document.querySelector('.studio-inline-text');
  assert(inline, 'clicking selected text opens the on-canvas editor');
  inline.textContent = 'Only 49 dollars';
  inline.dispatchEvent(Object.assign(new window.Event('keydown', { bubbles: true }), { key: 'Enter' }));
  await tick(); await tick();
  assert.equal(pkg.variants[0].overlay_text, 'Only 49 dollars');
  for (let i = 0; i < 6; i++) await tick();
  const chip = [...document.querySelectorAll('.studio-emphasis-word')].find(b => b.textContent === '49');
  assert(chip, 'each headline word can be highlighted');
  chip.click(); await tick(); await tick();
  assert.equal(JSON.stringify(pkg.variants[0].design.text_emphasis), '["49"]');
  assert(document.querySelector('.studio-safe-zone'), 'timestamp safe zone shows by default');
  document.getElementById('studio-safe-toggle').click(); await tick();
  assert.equal(document.querySelector('.studio-safe-zone'), null);
  // Phase C: score strip fixes, remix, insert, compare.
  pkg = makePackage();
  pkg.variants[0].overlay_text = 'This headline is far too long to read';
  pkg.variants[0].design.text_scale = 1;
  pkg.variants[0].design.text_bounds = { x: .7, y: .8, width: .25, height: .15 };
  pkg.variants[0].design_checks.push({ key: 'legibility', status: 'review', detail: 'small' });
  pkg.variants[0].overlay_options = ['Too long?'];
  pkg.frames = [{ filename: 'frame.jpg', timestamp: 0 }, { filename: 'b.jpg', timestamp: 5 }];
  api.mount(pkg);
  assert.equal(document.querySelector('.studio-score-item[data-check="words"]').classList.contains('warn'), true);
  document.getElementById('studio-fix-size').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].design.text_scale, 1.15, 'Bigger text bumps the scale');
  assert.equal(document.getElementById('studio-fix-safe'), null, 'only the renderer\'s pixel check flags the badge');
  pkg.variants[0].design_checks.push({ key: 'timestamp', status: 'review', detail: 'covered',
    fixes: { headline: { x: .6, y: .7, width: .25, height: .15 } } });
  api.render();
  document.getElementById('studio-fix-safe').click(); await tick(); await tick();
  assert.equal(JSON.stringify(pkg.variants[0].design.text_bounds), JSON.stringify({ x: .6, y: .7, width: .25, height: .15 }));
  document.getElementById('studio-remix-headline').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].overlay_text, 'Too long?');
  document.getElementById('studio-remix-frame').click(); await tick(); await tick();
  const frameBody = JSON.parse(requests.findLast(item => item.options.method === 'PUT').options.body);
  assert.equal(frameBody.frame_filename, 'b.jpg');
  assert.equal(frameBody.apply_frame_to_all, undefined, 'remix frame changes this option only');
  document.getElementById('studio-insert-arrow').click(); await tick(); await tick();
  const insert = requests.findLast(item => item.url.endsWith('/v1/elements'));
  assert(insert && JSON.parse(insert.options.body).kind === 'arrow');
  api.mount(pkg); // the mock answers non-PUT studio requests with an empty body
  document.getElementById('studio-compare-toggle').click(); await tick();
  assert.equal(document.querySelectorAll('.studio-compare-card').length, 1);
  document.getElementById('studio-compare-edit-v1').click(); await tick();
  assert.equal(document.querySelector('.studio-compare'), null);
  // Universal layer tools, text effects and subject cutout.
  pkg = makePackage();
  pkg.variants[0].design.layers = [layer('subject-1')];
  api.mount(pkg);
  document.getElementById('studio-layer-select-subject-1').click(); await tick();
  const shadowToggle = document.getElementById('studio-fx-shadow-subject-1');
  assert(shadowToggle, 'every image layer gets the effect switches');
  shadowToggle.checked = true; shadowToggle.dispatchEvent(new window.Event('change')); await tick(); await tick();
  assert.equal(pkg.variants[0].design.layers[0].shadow, true);
  assert.equal(document.getElementById('studio-fx-cutout-subject-1'), null, 'no cut-out switch outside the Cutout tab');
  document.getElementById('studio-fx-cutout-tools-subject-1').click(); await tick();
  assert.equal(visiblePanel()[0].id, 'studio-panel-cutout');
  assert(document.getElementById('studio-cutout-toggle-subject-1'), 'per-layer cut-out switch lives in the Cutout tab');
  assert.equal(document.getElementById('studio-outline-colour'), null, 'outline style lives only in the layer Appearance section');
  document.getElementById('studio-cutout-duplicate-subject-1').click(); await tick(); await tick();
  const dup = requests.findLast(item => item.url.endsWith('/v1/refine'));
  assert.equal(JSON.parse(dup.options.body).action, 'duplicate_as_cutout');
  api.mount(pkg);
  document.getElementById('studio-layer-select-headline').click(); await tick();
  const gradient = document.getElementById('studio-text-gradient');
  gradient.checked = true; gradient.dispatchEvent(new window.Event('change')); await tick(); await tick();
  assert.equal(pkg.variants[0].design.text_gradient, true);
  document.getElementById('studio-layer-select-background').click(); await tick();
  assert.equal(document.getElementById('studio-cut-out-subject'), null, 'not duplicated in the Background panel');
  document.getElementById('studio-tool-cutout').click(); await tick();
  document.getElementById('studio-cut-out-subject').click(); await tick(); await tick();
  assert.equal(JSON.parse(requests.findLast(item => item.url.endsWith('/v1/refine')).options.body).action, 'cut_out_subject_layer');
  // Typography + format templates.
  pkg = makePackage();
  pkg.variants[0].overlay_text = 'How smart is this guitar?';
  pkg.variants[0].available_presets = ['natural', 'big_statement', 'time_later', 'banner_statement'];
  pkg.variants[0].recommended_preset = 'big_statement';
  pkg.variants[0].design.layers = [layer('subject-1')];
  api.mount(pkg);
  document.getElementById('studio-command-style').click(); await tick();
  const big = document.getElementById('studio-layout-big_statement');
  assert(big && /Suggested/.test(big.textContent), 'format templates appear first, with the recommendation');
  document.getElementById('studio-layer-select-headline').click(); await tick();
  assert([...document.querySelectorAll('option')].some(option => option.value === 'banner'), 'colour-block text style');
  const tilt = document.getElementById('studio-text-rotation');
  tilt.value = '-4'; tilt.dispatchEvent(new window.Event('change')); await tick(); await tick();
  assert.equal(pkg.variants[0].design.text_rotation, -4);
  const hierarchy = document.getElementById('studio-text-hierarchy');
  hierarchy.checked = true; hierarchy.dispatchEvent(new window.Event('change')); await tick(); await tick();
  assert.equal(pkg.variants[0].design.text_hierarchy, true);
  assert(document.getElementById('studio-font-upload'), 'fonts can be added from the text panel');
  document.getElementById('studio-layer-select-subject-1').click(); await tick();
  const spin = document.getElementById('studio-fx-rotation-subject-1');
  spin.value = '15'; spin.dispatchEvent(new window.Event('change')); await tick(); await tick();
  assert.equal(pkg.variants[0].design.layers[0].rotation, 15);
  assert(document.querySelector('.studio-rotate-handle'), 'selected layers get a rotation handle');
  // Scan ±2s around the current frame and pick a moment.
  pkg = makePackage(); api.mount(pkg);
  document.getElementById('studio-layer-select-photo').click(); await tick();
  document.getElementById('studio-scan-nearby').click(); for (let i = 0; i < 6; i++) await tick();
  const nearbyFrames = document.querySelectorAll('.studio-nearby-frame');
  assert.equal(nearbyFrames.length, 2);
  assert(nearbyFrames[1].classList.contains('best') && /Best/.test(nearbyFrames[1].textContent));
  nearbyFrames[1].click(); for (let i = 0; i < 6; i++) await tick();
  assert.equal(pkg.variants[0].frame_filename, 'burst/b.jpg');
  assert(document.querySelector('.studio-nearby-frame.current'), 'the strip stays and marks the chosen moment');
  // Editor shell: rail, floating toolbar, layers panel, history, shortcuts, real template previews.
  pkg = makePackage(); pkg.variants[0].overlay_text = 'Smart guitar';
  pkg.variants[0].design.text_bounds = { x: .05, y: .3, width: .4, height: .3 };
  pkg.variants[0].design.layers = [layer('subject-1')];
  api.mount(pkg);
  assert(document.getElementById('thumbnail-studio').classList.contains('studio-shell'), 'full-window editor shell');
  assert(document.getElementById('studio-back') && document.getElementById('studio-help-btn'), 'top bar actions');
  document.getElementById('studio-tool-text').click(); await tick();
  assert.equal(visiblePanel()[0].id, 'studio-panel-text', 'Text tool selects the headline');
  assert(document.getElementById('studio-float-gradient'), 'floating toolbar for the headline');
  document.getElementById('studio-float-gradient').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].design.text_gradient, true);
  document.getElementById('studio-layer-select-subject-1').click(); await tick();
  document.getElementById('studio-float-glow').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].design.layers[0].glow, true, 'floating toolbar toggles layer effects');
  assert(document.querySelector('.studio-layer-row .studio-layer-thumb img'), 'layer rows have thumbnails');
  document.querySelector('[aria-label="Lock Subject-1"], [aria-label^="Lock "]').click(); await tick(); await tick();
  assert.equal(pkg.variants[0].design.layers[0].locked, true, 'layers can be locked');
  const nameButton = document.getElementById('studio-layer-select-subject-1');
  nameButton.dispatchEvent(new window.Event('dblclick', { bubbles: true }));
  const rename = document.querySelector('.studio-layer-rename');
  rename.value = 'Me';
  rename.dispatchEvent(Object.assign(new window.Event('keydown', { bubbles: true }), { key: 'Enter' })); await tick(); await tick();
  assert.equal(pkg.variants[0].design.layers[0].name, 'Me', 'double-click renames a layer');
  document.getElementById('studio-history-btn').click(); await tick();
  const historyItems = [...document.querySelectorAll('.studio-history-list .ghost-btn')].map(b => b.textContent);
  assert(historyItems.includes('Rename Me') && historyItems.includes('Lock/unlock Subject-1'), `history labels: ${historyItems}`);
  document.dispatchEvent(keyEvent({ key: '?', bubbles: true })); await tick();
  assert.equal(document.querySelector('.studio-shortcuts').hidden, false, '? opens the shortcut sheet');
  document.dispatchEvent(keyEvent({ key: 'Escape', bubbles: true })); await tick();
  assert.equal(document.querySelector('.studio-shortcuts').hidden, true);
  document.getElementById('studio-command-style').click();
  await new Promise(resolve => setTimeout(resolve, 700));
  for (let i = 0; i < 8; i++) await new Promise(resolve => setTimeout(resolve, 0));
  assert(document.querySelector('#studio-layout-natural .studio-layout-real'), 'template gallery shows real renders');
  // Background library: listed in the Background panel, click to use, two-click delete.
  pkg = makePackage(); api.mount(pkg);
  document.getElementById('studio-layer-select-background').click();
  for (let i = 0; i < 6; i++) await tick();
  const bgTile = document.querySelector('[aria-label="Use background Studio wall"]');
  assert(bgTile, 'library backgrounds are listed in the Background panel');
  assert([...document.getElementById('studio-scene-treatment').options].some(option => option.value === 'library'));
  bgTile.click(); for (let i = 0; i < 4; i++) await tick();
  const used = requests.findLast(item => item.url.endsWith('/v1/background'));
  assert(used && JSON.parse(used.options.body).filename === 'Studio-wall--a1b2c3.jpg');
  api.mount(pkg); document.getElementById('studio-layer-select-background').click(); for (let i = 0; i < 4; i++) await tick();
  const del = document.querySelector('.studio-bg-delete');
  del.click(); await tick();
  assert(!requests.some(item => item.options.method === 'DELETE'), 'first click only asks to confirm');
  del.click(); for (let i = 0; i < 4; i++) await tick();
  assert(requests.some(item => item.options.method === 'DELETE' && item.url.includes('Studio-wall')), 'second click deletes');
  console.log('Studio UI: tabs, layout selection, saved context, warning severity, busy state and draft actions passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
