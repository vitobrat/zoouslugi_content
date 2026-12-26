/** Run in an offline worker: node tests/verify-pi-ws-rpc.mjs [path/to/bundle/cli.js]. */
import assert from "node:assert/strict";
import {execFileSync, spawn} from "node:child_process";
import {createHash} from "node:crypto";
import {once} from "node:events";
import fs from "node:fs";
import {createServer} from "node:https";
import {dirname, join, resolve} from "node:path";
import {createInterface} from "node:readline";
import {WebSocketServer} from "/opt/studio-cli/node_modules/ws/wrapper.mjs";

const cli = resolve(process.argv[2] ?? "/opt/studio-cli/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js");
const chunk = join(dirname(cli), "chunks/openai-codex-responses-QDGDHVR3.js");
console.log("Pi chunk SHA-256:", createHash("sha256").update(fs.readFileSync(chunk)).digest("hex"));
const root = fs.mkdtempSync("/tmp/ws-rpc-");
const cert = join(root, "ca.pem");
const key = join(root, "key.pem");
const ws = new WebSocketServer({noServer: true});
const cases = new Map();
const server = createServer();
const sockets = new Set();
const children = new Set();

function complete(socket, number) {
    const item = {id: `m${number}`, type: "message", role: "assistant", content: []};
    const part = {type: "output_text", text: "", annotations: []};
    const response = {id: `r${number}`, status: "completed", output: []};
    for (const event of [
        {type: "response.created", response: {id: response.id}},
        {type: "response.output_item.added", output_index: 0, item},
        {type: "response.content_part.added", output_index: 0, content_index: 0, part},
        {type: "response.output_text.delta", output_index: 0, content_index: 0, delta: "ok"},
        {type: "response.output_item.done", output_index: 0, item: {...item, content: [{...part, text: "ok"}]}},
        {type: "response.completed", response},
    ]) socket.send(JSON.stringify(event));
}

server.on("connection", socket => {
    sockets.add(socket);
    socket.once("close", () => sockets.delete(socket));
});
server.on("request", (req, res) => {
    const state = cases.get(req.url);
    assert.ok(state, "Unexpected HTTP path");
    state.http++;
    res.writeHead(400).end();
});
server.on("upgrade", (req, socket, head) => {
    const state = cases.get(req.url);
    assert.ok(state, "Unexpected Upgrade path");
    state.upgrades++;
    if (state.name === "reject") {
        socket.end("HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
        return;
    }
    ws.handleUpgrade(req, socket, head, client => {
        client.on("message", data => {
            const frame = JSON.parse(data);
            assert.equal(frame.type, "response.create");
            assert.ok(frame.prompt_cache_key === state.sessionId, "Wrong session key");
            if (state.creates === 1) assert.equal(frame.previous_response_id, "r1");
            state.creates++;
            state.received.resolve();
            switch (state.name) {
                case "reuse": return complete(client, state.creates);
                case "hold": return;
                case "drop": return client.terminate();
                case "started":
                    client.send(JSON.stringify({type: "response.created", response: {id: "r"}}));
                    return client.close();
                case "missing":
                case "late-missing":
                    if (state.creates === 1) return complete(client, 1);
                    if (state.creates > 2) return client.terminate();
                    if (state.name === "late-missing") {
                        client.send(JSON.stringify({type: "response.created", response: {id: "r"}}));
                    }
                    return client.send(JSON.stringify({type: "error", code: "previous_response_not_found"}));
                case "limit":
                    return client.send(JSON.stringify({type: "error", code: "websocket_connection_limit_reached"}));
                default: assert.fail("Unexpected scenario");
            }
        });
    });
});

/** Isolate each CLI process and direct the installed Codex API to the TLS fixture. */
async function session(name) {
    const home = join(root, name, "home");
    const cwd = join(root, name, "studio");
    const agent = join(home, ".pi/agent");
    fs.mkdirSync(agent, {recursive: true});
    fs.mkdirSync(join(cwd, ".pi"), {recursive: true});
    fs.copyFileSync(".pi/settings.json", join(cwd, ".pi/settings.json"));
    const token = btoa(JSON.stringify({"https://api.openai.com/auth": {chatgpt_account_id: "fixture"}}));
    const fixture = {
        baseUrl: `https://127.0.0.1:${server.address().port}/${name}`,
        api: "openai-codex-responses", apiKey: `local.${token}.local`,
        models: [{id: "fixture", reasoning: true, input: ["text"]}],
    };
    fs.writeFileSync(join(agent, "models.json"), JSON.stringify({providers: {fixture}}));
    const state = {name, upgrades: 0, creates: 0, http: 0, received: Promise.withResolvers()};
    cases.set(`/${name}/codex/responses`, state);
    const child = spawn(process.execPath, [cli, "--offline", "--mode", "rpc", "--provider", "fixture",
        "--model", "fixture", "--thinking", "high", "--no-session", "--no-context-files", "--no-tools",
        "--approve", "--no-mcp", "--no-skills", "--no-extensions", "--no-prompt-templates"], {
        cwd, env: {HOME: home, PATH: process.env.PATH, NODE_EXTRA_CA_CERTS: cert},
        stdio: ["pipe", "pipe", "ignore"], timeout: 20000, killSignal: "SIGKILL",
    });
    children.add(child);
    const exited = once(child, "exit");
    child.once("exit", () => children.delete(child));
    const events = createInterface({input: child.stdout})[Symbol.asyncIterator]();
    const send = command => child.stdin.write(JSON.stringify(command) + "\n");
    async function read() {
        const line = await events.next();
        assert.ok(!line.done, `${name}: unexpected RPC closure`);
        return JSON.parse(line.value);
    }
    send({type: "get_state"});
    let handshake;
    do { handshake = await read(); } while (handshake.type !== "response");
    assert.equal(handshake.command, "get_state");
    assert.equal(handshake.data.model.api, "openai-codex-responses");
    assert.equal(handshake.data.thinkingLevel, "high");
    state.sessionId = handshake.data.sessionId;
    assert.ok(state.sessionId);
    return {
        sessionId: state.sessionId,
        abort: () => send({type: "abort"}),
        received: state.received.promise,
        async turn(expected) {
            const before = state.creates;
            send({type: "prompt", message: "ok"});
            const reasons = [];
            let started = false, settled = false, aborted = false;
            while (!started || !settled || (expected === "aborted" && !aborted)) {
                const event = await read();
                assert.notEqual(event.type, "auto_retry_start");
                if (event.type === "response") {
                    assert.equal(event.success, true, `${name}: ${event.command} rejected`);
                    if (event.command === "prompt") {
                        assert.equal(event.data.disposition, "started");
                        started = true;
                    }
                    if (event.command === "abort") aborted = true;
                }
                if (event.type === "message_end" && event.message.role === "assistant") {
                    reasons.push(event.message.stopReason);
                    if (expected === "stop") assert.equal(event.message.content[0].text, "ok");
                }
                if (event.type === "agent_settled") settled = true;
            }
            assert.deepEqual(reasons, [expected], name);
            console.log(name, expected, "received create delta:", state.creates - before, "HTTP:", state.http);
            assert.equal(state.creates - before, name === "reject" ? 0 : 1);
            assert.equal(state.http, 0);
        },
        async finish(creates) {
            child.stdin.end();
            assert.deepEqual(await exited, [0, null], `${name}: unclean RPC exit`);
            const counts = [state.upgrades, state.creates, state.http];
            console.log(name, "upgrades, creates, HTTP:", counts);
            assert.deepEqual(counts, [1, creates, 0], name);
        },
    };
}

try {
    execFileSync("openssl", ["req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert],
    {stdio: "ignore", timeout: 5000});
    server.setSecureContext({key: fs.readFileSync(key), cert: fs.readFileSync(cert)});
    server.listen(0, "127.0.0.1");
    await once(server, "listening");

    // Keep one request in flight while an independent process reuses its own connection.
    const [held, other] = await Promise.all([session("hold"), session("reuse")]);
    assert.ok(held.sessionId !== other.sessionId, "Shared session key");
    const stopped = held.turn("aborted");
    await Promise.race([held.received, stopped.then(() => assert.fail("Stopped before create"))]);
    await other.turn("stop");
    held.abort();
    await stopped;
    await other.turn("stop");
    await Promise.all([held.finish(1), other.finish(2)]);

    for (const name of ["reject", "drop", "started", "limit", "missing", "late-missing"]) {
        const test = await session(name);
        const continuation = name.endsWith("missing");
        if (continuation) await test.turn("stop");
        await test.turn("error");
        await test.finish(name === "reject" ? 0 : continuation ? 2 : 1);
    }
} finally {
    for (const child of children) child.kill("SIGKILL");
    for (const client of ws.clients) client.terminate();
    for (const socket of sockets) socket.destroy();
    ws.close();
    server.close();
    fs.rmSync(root, {recursive: true, force: true});
}
