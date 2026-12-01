/* Whole-PNG editorial motion, NOT a walk, gesture, facial or limb animation. */
(function (api) {
  'use strict';
  api.mascotReveal = function (scene, { target, id, at = 0, enter = 0.45, hold = 1.5, rise = 32 }) {
    const element = scene.target(target);
    if (!Number.isFinite(hold) || hold < 1.5 || !Number.isFinite(rise)) throw new Error('Mascot requires a finite readable hold.');
    scene.windowAt(at, enter);
    scene.windowAt(at, enter + hold);
    scene.claim(element, ['opacity', 'y'], at, enter + hold);
    scene.initial(element, { opacity: 0, y: rise });
    scene.tl.fromTo(element, { opacity: 0, y: rise }, {
      opacity: 1, y: 0, duration: enter, ease: 'power3.out', immediateRender: false,
    }, at);
    return scene.sync(id, { start: at, settle: at + enter, holdEnd: at + enter + hold, end: at + enter + hold });
  };

  api.mascotAttention = function (scene, { target, id, at, duration = 0.45, hold = 1.5, scale = 1.035 }) {
    const element = scene.target(target);
    if (!Number.isFinite(scale) || scale < 1 || scale > 1.06 || !Number.isFinite(hold) || hold < 1.5) {
      throw new Error('Attention is one small uniform approach followed by rest.');
    }
    scene.windowAt(at, duration);
    scene.windowAt(at, duration + hold);
    scene.claim(element, ['scale'], at, duration + hold);
    scene.initial(element, { scale: 1, transformOrigin: '50% 100%' });
    scene.tl.fromTo(element, { scale: 1 }, {
      scale, duration, ease: 'power2.out', immediateRender: false,
    }, at);
    return scene.sync(id, { start: at, settle: at + duration, holdEnd: at + duration + hold, end: at + duration + hold });
  };
})(window.ZuMotion);
