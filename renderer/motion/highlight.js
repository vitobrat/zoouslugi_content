/* A single accent-soft band behind ink, or accent rule clear of glyphs. */
(function (api) {
  'use strict';
  api.highlight = function (scene, { target, id, at, duration = 0.35, hold = 1.5 }) {
    const element = scene.target(target);
    if (!Number.isFinite(hold) || hold < 1.5) throw new Error('Highlight must finish and rest.');
    scene.windowAt(at, duration);
    scene.windowAt(at, duration + hold);
    scene.claim(element, ['scaleX'], at, duration + hold);
    scene.initial(element, { scaleX: 0, transformOrigin: '0% 50%' });
    scene.tl.fromTo(element, { scaleX: 0 }, {
      scaleX: 1, duration, ease: 'power2.out', immediateRender: false,
    }, at);
    return scene.sync(id, { start: at, settle: at + duration, holdEnd: at + duration + hold, end: at + duration + hold });
  };
})(window.ZuMotion);
