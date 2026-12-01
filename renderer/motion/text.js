/* Authored semantic block lines; never splits/replaces approved copy. */
(function (api) {
  'use strict';
  api.textLines = function (scene, { targets, id, at = 0, enter = 0.45, stagger = 0.1, words, hold = api.readingHold(words), rise = 24 }) {
    if (!Array.isArray(targets) || !targets.length || targets.length > 8 || !Number.isFinite(stagger) || stagger < 0 || !Number.isFinite(rise)) {
      throw new Error('Text needs explicit finite ordered line targets.');
    }
    if (!Number.isFinite(hold) || hold < api.readingHold(words)) throw new Error('Text hold is shorter than the frame reading estimate.');
    scene.windowAt(at, enter);
    const settle = at + enter + stagger * (targets.length - 1);
    scene.windowAt(at, settle - at + hold);
    const elements = targets.map(selector => scene.target(selector));
    if (new Set(elements).size !== elements.length) throw new Error('Text line target repeated.');
    elements.forEach((element, index) => {
      scene.claim(element, ['opacity', 'y'], at + index * stagger, settle + hold - at - index * stagger);
      scene.initial(element, { opacity: 0, y: rise });
      scene.tl.fromTo(element, { opacity: 0, y: rise }, {
        opacity: 1, y: 0, duration: enter, ease: 'power3.out', immediateRender: false,
      }, at + index * stagger);
    });
    return scene.sync(id, { start: at, settle, holdEnd: settle + hold, end: settle + hold });
  };
})(window.ZuMotion);
