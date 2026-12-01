/* Whole original SVG only: natural reveal, no flash, no letter manipulation. */
(function (api) {
  'use strict';
  api.logoLockup = function (scene, { target, id, at = 0, enter = 0.45, hold = 1.5, rise = 16 }) {
    const element = scene.target(target);
    if (!Number.isFinite(hold) || hold < 1.5 || !Number.isFinite(rise)) throw new Error('Logo requires a readable hold and finite displacement.');
    scene.windowAt(at, enter);
    scene.windowAt(at, enter + hold);
    scene.claim(element, ['opacity', 'y'], at, enter + hold);
    scene.initial(element, { opacity: 0, y: rise });
    scene.tl.fromTo(element, { opacity: 0, y: rise }, {
      opacity: 1, y: 0, duration: enter, ease: 'power2.out', immediateRender: false,
    }, at);
    return scene.sync(id, { start: at, settle: at + enter, holdEnd: at + enter + hold, end: at + enter + hold });
  };
})(window.ZuMotion);
