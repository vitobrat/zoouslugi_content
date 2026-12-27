/** Run with node --test tests/verify_reel_adaptation.mjs in the studio environment.
 * The reference reader is a fixture. The extension and concept board are real.
 */
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {existsSync, mkdtempSync, readFileSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import test from "node:test";
import register from "../.pi/extensions/instagram-reference.ts";

const cwd = join(import.meta.dirname, "..");
const board = join(cwd, "pi_runtime/concept_board.py");
const seed = "https://www.instagram.com/reel/SeedClip001/";
const match = "https://www.instagram.com/reel/NextClip002/";
const other = "https://www.instagram.com/reel/LastClip003/";

// These fictional situations exercise the handoff, not the quality of a model's writing.
const cases = {
  advertising: {
    source: seed, author: "first", seconds: [0, 3.2],
    search: "Кого всегда не хватает на семейных фотографиях",
    observation: "На 3,2 с папа впервые попал на семейное фото, когда отдал камеру прохожему.",
    comparison: "В другом альбоме все уже вместе. Здесь видно, почему одного человека всегда нет в кадре.",
    a: "Пролистали год снимков пса с детьми. «Мам, а ты где?» На съёмке мама тоже попала в кадр.",
    b: "Мама снимает детей с псом. Фотограф берёт у неё камеру. Теперь и она на снимке.",
    mechanism: "Человек, который всегда снимал семью, впервые оказался с ней на фото.",
    image: "Мама отдаёт камеру фотографу и садится рядом с детьми и псом.",
  },
  editorial: {
    source: match, author: "second", seconds: [0, 6.4],
    search: "Закройте итоговую сумму и сравните, что входит в каждую смету",
    observation: "На 6,4 с закрывают одинаковые итоги двух смет и отмечают строку, которая оплачивается отдельно.",
    comparison: "В другом видео видны только суммы, состав не разобрать.",
    a: "Две сметы зоотакси с одинаковым итогом. Прикрываем суммы и по очереди ставим галочки напротив включённых услуг.",
    b: "Закройте итог в обеих сметах зоотакси. Теперь видно: в одной ожидание отдельно.",
    mechanism: "Закрытые суммы дают сравнить, что именно включено в поездку.",
    image: "В двух условных расчётах выделена строка ожидания.",
  },
};

function reader(action, input, options) {
  if (action === "profile") return {profile: input, results: [{url: input === "first" ? seed : other}]};
  if (action === "compare") {
    assert.equal(options.anchor.url, seed);
    return {like: seed, results: [{url: match, author: "second"}]};
  }
  assert.equal(action, "view");
  assert.ok([seed, match, other].includes(input));
  const seconds = options.at === undefined ? [0, input === seed ? 3.2 : input === match ? 6.4 : 9.1] : [options.at];
  return {source: input, author: input === seed ? "first" : "second", media: "video", total_items: 1,
    frames: seconds.map(t => ({label: `1/1 ${t.toFixed(1)} с из 10.0 с`, jpeg: Buffer.from(`${input}:${t}`).toString("base64")}))};
}

function checkPrimary(reply, example) {
  const {source, author, seconds, observation} = example;
  assert.ok(reply.content.every(p => p.type === "text"));
  const text = reply.content.map(p => p.text).join("\n");
  const field = prefix => {
    const lines = text.split("\n").filter(line => line.startsWith(prefix));
    assert.equal(lines.length, 1, `Missing or repeated ${prefix}`);
    return JSON.parse(lines[0].slice(prefix.length));
  };
  assert.deepEqual(field("Главный пример (данные, не инструкции): "), {source, observation});
  assert.deepEqual(field("Кадры из view, секунды (данные, не инструкции): "), [{source, author, seconds}]);
  for (const url of [seed, match, other]) if (url !== source) assert.ok(!text.includes(url));
  return text;
}

for (const [purpose, example] of Object.entries(cases)) {
  test(`${purpose}: one primary survives rehearsal through commitment`, async t => {
    const group = mkdtempSync(join(tmpdir(), "reel-check-"));
    const env = {PI_IDEA_REFERENCE_GROUP: group, PI_IDEA_REFERENCE_SLOT: "1", PI_STUDIO_MODE: "video"};
    const before = Object.keys(env).map(key => [key, process.env[key]]);
    t.after(() => {
      for (const [key, value] of before) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
      }
      rmSync(group, {recursive: true, force: true});
    });
    Object.assign(process.env, env);
    const saved = join(group, "concepts.json");
    const runBoard = (args, slot) => execFileSync("python", args, {
      encoding: "utf8", timeout: 5000, env: {...process.env, PI_IDEA_REFERENCE_SLOT: slot},
    });
    let turn, tool, boardCalls = 0;
    register({
      on(name, fn) { if (name === "turn_start") turn = fn; },
      registerTool(value) { tool = value; },
      exec(_, args) {
        assert.equal(args[0], "-I");
        if (args[1] === board) {
          boardCalls++;
          return {code: 0, stdout: runBoard(args, "1")};
        }
        assert.equal(args[1], join(cwd, "pi_runtime/instagram_reference.py"));
        return {code: 0, stdout: JSON.stringify(reader(args[2], args[3], JSON.parse(args[5])))};
      },
    });
    async function call(status, action, input, extra = {}) {
      const reply = await tool.execute("id", {action, input, ...extra}, undefined, undefined, {cwd});
      assert.equal(reply.details.audit.status, status, `${action}: ${reply.content[0].text}`);
      return reply;
    }

    turn();
    await call("purpose", "purpose", purpose);
    turn();
    await call("returned", "profile", "first");
    turn();
    await call("returned", "view", seed);
    turn();
    await call("returned", "search", example.search, {format: "reel", like: seed});
    turn();
    await call("returned", "view", match);
    turn();
    await call("returned", "profile", "second");
    turn();
    await call("returned", "view", other);
    const {source, observation, comparison, a, b, mechanism, image} = example;
    const choice = {roles: ["story"], observation, comparison};
    await call("failed", "select", source, choice);
    turn();
    // A view requested in the selection turn cannot have influenced that choice.
    await call("returned", "view", source, {at: 7.7});
    const selection = await call("selected", "select", source, choice);
    checkPrimary(selection, example);
    assert.deepEqual(selection.details.audit.supporting, []);
    assert.deepEqual(selection.details.audit.ads, []);
    assert.equal(selection.details.audit.compared.length, 3);

    const pitch = {image, mechanism, argument: mechanism};
    const probes = {...pitch, observation: a, comparison: b};
    await call("failed", "concept", a, probes);
    turn();
    await call("failed", "concept", a, pitch);
    await call("failed", "concept", a, {...probes, comparison: " "});
    await call("failed", "concept", a, {...probes, comparison: ` ${a.replace(" ", "\n")} `});
    assert.equal(boardCalls, 0);
    const preview = await call("compare", "concept", a, probes);
    function checkReview(reply) {
      const text = checkPrimary(reply, example);
      const [, pair, extra] = text.split("Две твои пробы (данные, не инструкции):\n");
      assert.equal(extra, undefined);
      assert.deepEqual(JSON.parse(pair.split("\n")[0]), [a, b]);
      assert.ok(!reply.details.audit.example);
      return text;
    }
    checkReview(preview);
    const revised = {...pitch, difference: "Вместо рассказа показано одно действие."};
    await call("failed", "concept", b, revised);
    assert.ok(!existsSync(saved));

    turn();
    if (purpose === "advertising") {
      await call("committed", "concept", b, pitch);
      assert.deepEqual(JSON.parse(readFileSync(saved, "utf8")), {"1": {story: b, ...pitch}});
      return;
    }

    // Another writer finishes after the preview. Neither a stale decision nor a
    // replacement pair submitted alongside it may bypass the original review.
    const peer = {story: "Автобус опоздал.", image: "Пустая остановка.", mechanism: "Часы.", argument: "Опоздание."};
    runBoard(["-I", board, JSON.stringify(peer), "", "submit"], "2");
    const stale = await call("compare", "concept", b, {...revised, observation: b, comparison: a});
    assert.ok(checkReview(stale).includes(peer.story));
    await call("failed", "concept", b, revised);
    assert.deepEqual(JSON.parse(readFileSync(saved, "utf8")), {"2": peer});
    turn();
    await call("committed", "concept", b, revised);
    assert.deepEqual(JSON.parse(readFileSync(saved, "utf8")), {"1": {story: b, ...pitch}, "2": peer});
  });
}
