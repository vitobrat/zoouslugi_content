/* The assembler keeps ONE object alive across the seam. Geometry is authored. */
(function (api) {
  'use strict';
  api.sharedObject = function (scene, { target, id, at, duration = 0.35, hold = 1.5, from, to }) {
    if (scene.owner !== 'assembler') throw new Error('Only assembler owns a shared-object seam.');
    const element = scene.target(target);
    const keys = ['x', 'y', 'scale'];
    if (!from || !to || !keys.every(key => Number.isFinite(from[key]) && Number.isFinite(to[key])) || from.scale <= 0 || to.scale <= 0) {
      throw new Error('Shared object needs authored finite x/y/uniform-scale endpoints.');
    }
    if (!Number.isFinite(hold) || hold < 1.5) throw new Error('Shared object must settle and hold.');
    scene.windowAt(at, duration);
    scene.windowAt(at, duration + hold);
    scene.claim(element, keys, at, duration + hold);
    const first = { x: from.x, y: from.y, scale: from.scale };
    const last = { x: to.x, y: to.y, scale: to.scale };
    scene.initial(element, { ...first, transformOrigin: '0% 0%' });
    scene.tl.fromTo(element, first, {
      ...last, duration, ease: 'power2.inOut', immediateRender: false,
    }, at);
    return scene.sync(id, { start: at, settle: at + duration, holdEnd: at + duration + hold, end: at + duration + hold });
  };
})(window.ZuMotion);
