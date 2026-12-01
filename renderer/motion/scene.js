/* Local authoring helpers for HyperFrames 0.8.181 / GSAP 3.14.2. No autoplay. */
(function (global) {
  'use strict';
  const api = global.ZuMotion || (global.ZuMotion = {});
  const identifier = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/;

  api.createScene = function ({ gsap, root, id, duration, owner = 'scene' }) {
    if (!gsap || typeof gsap.timeline !== 'function' || !root || typeof id !== 'string' || !identifier.test(id) || !Number.isFinite(duration) || duration <= 0) {
      throw new Error('Motion requires a scoped root, unique composition id and finite duration.');
    }
    if (!['scene', 'assembler'].includes(owner)) throw new Error('Unknown motion owner.');
    const tl = gsap.timeline({ paused: true });
    const claims = new Map(), initials = new Map(), cues = new Map();
    let finished = false;
    function target(selector) {
      const nodes = typeof selector === 'string' ? root.querySelectorAll(selector) : [selector];
      if (nodes.length !== 1 || !nodes[0] || !root.contains(nodes[0]) || nodes[0] === root || !nodes[0].id.startsWith(id + '-') || nodes[0].classList.contains('clip')) {
        throw new Error('Motion target must be exactly one non-clip descendant: ' + selector);
      }
      for (let parent = nodes[0]; parent !== root; parent = parent.parentElement) {
        if (parent.hasAttribute('data-composition-id') || parent.hasAttribute('data-composition-src')) {
          throw new Error('A composition cannot animate another composition or its descendants.');
        }
      }
      return nodes[0];
    }
    function windowAt(at, seconds) {
      if (finished || !Number.isFinite(at) || at < 0 || !Number.isFinite(seconds) || seconds <= 0 || at + seconds > duration + 1e-8) {
        throw new Error('Motion window must fit the finite composition; no post-finalization patches.');
      }
    }
    function claim(element, channels, at, seconds) {
      windowAt(at, seconds);
      channels = Array.from(new Set(channels.flatMap(channel => channel === 'scale' ? ['scaleX', 'scaleY'] : [channel])));
      const records = claims.get(element) || [];
      for (const old of records) {
        if (at < old.end - 1e-8 && at + seconds > old.at + 1e-8 && channels.some(channel => old.channels.includes(channel))) {
          throw new Error('Overlapping motion ownership on ' + element.id);
        }
      }
      records.push({ channels, at, end: at + seconds });
      claims.set(element, records);
    }
    function initial(element, values) {
      if (finished) throw new Error('Motion already finalized.');
      const known = initials.get(element) || new Set();
      const fresh = {};
      for (const [key, value] of Object.entries(values)) {
        if (!known.has(key)) { fresh[key] = value; known.add(key); }
      }
      initials.set(element, known);
      if (Object.keys(fresh).length) tl.set(element, fresh, 0);
    }
    function sync(cueId, { start, settle, holdEnd, end }) {
      if (finished || typeof cueId !== 'string' || !identifier.test(cueId) || cues.has(cueId)) throw new Error('Motion cue ids must be unique.');
      if (![start, settle, holdEnd, end].every(Number.isFinite) || start < 0 || settle < start || holdEnd < settle || end < holdEnd || end > duration + 1e-8) {
        throw new Error('Invalid ordered motion sync points.');
      }
      const cue = Object.freeze({ id: id + '-' + cueId, start, settle, holdEnd, end });
      for (const key of ['start', 'settle', 'holdEnd', 'end']) tl.addLabel(cue.id + '-' + key, cue[key]);
      cues.set(cueId, cue);
      return cue;
    }
    function finish() {
      if (finished) throw new Error('Motion timeline already finalized.');
      if (tl.duration() > duration + 1e-8) throw new Error('Timeline exceeds composition duration.');
      if (global.__timelines && global.__timelines[id]) throw new Error('Composition timeline already has an owner: ' + id);
      finished = true;
      return tl;
    }
    return Object.freeze({ tl, root, id, duration, owner, target, windowAt, claim, initial, sync, finish });
  };

  api.readingHold = function (words) {
    if (!Number.isInteger(words) || words < 0) throw new Error('Reading word count must be a non-negative integer.');
    return Math.max(1.5, words / 2.5);
  };
})(window);
