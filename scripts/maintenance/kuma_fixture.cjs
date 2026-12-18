// Run only in the pinned Kuma container. Stdin is generated synthetic data.
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const { setTimeout: sleep } = require("node:timers/promises");
const { io } = require("socket.io-client");

const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
const { monitors, page, owner, channel, action } = cfg;
const base = "http://127.0.0.1:3001";
const upload = "/app/data/upload/rehearsal.bin";
const socket = io(base, { transports: ["websocket"], autoConnect: false, reconnection: false });
const events = [];
const states = new Map();
const messages = [];
let phase = "isolation";
let probes = 0;
let requests = 0;
let failures = 0;
let outage = false;
let invalid = false;
let list;
let channels;
socket.on("monitorList", (value) => { list = value; });
socket.on("notificationList", (value) => { channels = value; });
socket.on("heartbeat", (beat) => {
    states.set(beat.monitorID, beat.status);
    if (beat.monitorID === owner.monitor) {
        events.push(beat.status);
    }
});

async function until(condition, what, ms = 18000) {
    phase = what;
    const deadline = Date.now() + ms;
    while (!condition()) {
        assert(Date.now() < deadline && !invalid);
        await sleep(50);
    }
}

async function rpc(name, ...args) {
    phase = name;
    const response = await new Promise((resolve, reject) => {
        socket.timeout(12000).emit(name, ...args, (err, value) => err ? reject(err) : resolve(value));
    });
    if (name !== "needSetup") {
        assert.equal(response?.ok, true);
    }
    return response;
}

function handle(req, res) {
    const reply = (status) => {
        res.writeHead(status, { "Content-Type": "application/json" });
        res.end('{"ok":true}');
    };
    requests++;
    if (req.method === "GET") {
        if (req.url === "/gateway") {
            probes++;
            if (outage || failures > 0) {
                failures--;
                return reply(503);
            }
        }
        return reply(200);
    }
    let body = "";
    req.on("data", (data) => { body += data; });
    req.on("end", () => {
        try {
            assert.equal(req.method, "POST");
            assert.equal(req.url, "/bot" + channel.telegramBotToken + "/sendMessage");
            const data = JSON.parse(body);
            const text = messages.length === 0
                ? "Ops Board DOWN: " + cfg.alias + ". Check Ops Board."
                : "Ops Board RECOVERED: " + cfg.alias + ".";
            assert.deepEqual(data, {
                text, chat_id: channel.telegramChatID, disable_notification: false,
                protect_content: true, link_preview_options: { is_disabled: true },
            });
            messages.push(probes);
            reply(200);
        } catch {
            invalid = true;
            reply(400);
        }
    });
}

async function seed() {
    const created = await rpc("addNotification", channel, null);
    assert.equal(created.id, owner.id);
    for (const m of monitors) {
        // A retired monitor must not cause ID renumbering during recovery.
        if (m.id === owner.monitor) {
            const retired = await rpc("add", { ...m.payload, name: "Retired", active: false, notificationIDList: {} });
            await rpc("deleteMonitor", retired.monitorID, false);
        }
        const result = await rpc("add", { ...m.payload, active: false });
        assert.equal(result.monitorID, m.id);
    }
    await rpc("addStatusPage", page.title, page.slug);
    const core = monitors.filter((m) => m.frontend).map(({ id }) => ({ id }));
    await rpc("saveStatusPage", page.slug, page, page.logo, [{ name: page.title, monitorList: core }]);
    fs.writeFileSync(upload, Buffer.from(cfg.file, "base64"), { flag: "wx" });
}

async function validate(frontends, active) {
    await rpc("getMonitorList");
    phase = "monitor identities and alert policy";
    assert.equal(Object.keys(list).length, monitors.length);
    for (const { id, payload, frontend } of monitors) {
        const m = list[id];
        assert.equal(m.id, id);
        assert.equal(m.name, payload.name);
        assert.equal(m.url, frontends && frontend ? frontend : payload.url);
        assert.equal(m.type, "http");
        assert.equal(Boolean(m.active), active);
        for (const key of ["interval", "retryInterval", "resendInterval", "maxretries", "notificationIDList"]) {
            assert.deepEqual(m[key], payload[key]);
        }
    }
    phase = "fake channel";
    assert.equal(channels.length, 1);
    assert.equal(channels[0].id, owner.id);
    const provider = JSON.parse(channels[0].config);
    for (const [key, value] of Object.entries(channel)) {
        assert.deepEqual(provider[key], value);
    }
    phase = "upload";
    assert.equal(fs.readFileSync(upload).toString("base64"), cfg.file);
    const status = await rpc("getStatusPage", page.slug);
    assert.equal(status.config.title, page.title);
    assert(status.config.published);
}

async function checkPage() {
    phase = "public status page";
    const res = await fetch(base + "/api/status-page/heartbeat/" + page.slug);
    assert(res.ok);
    const { heartbeatList } = await res.json();
    assert.deepEqual(Object.keys(heartbeatList).sort(),
        monitors.filter((m) => m.frontend).map((m) => String(m.id)).sort());
    for (const beats of Object.values(heartbeatList)) {
        assert.equal(beats.at(-1).status, 1);
    }
}

async function exercise() {
    phase = "healthy baseline";
    await until(() => monitors.every(({ id }) => states.get(id) === 1), phase);
    await checkPage();
    assert(!invalid && messages.length === 0);
    if (action === "seed") {
        await until(() => events.length >= 3, "multiple healthy polls");
        return;
    }

    // First a brief interruption, then a sustained outage. Request positions
    // prove the alert came on the sixth failure, with no repeat on the seventh.
    let start = probes;
    failures = 5;
    await until(() => events.length >= start + 6, "five retries");
    assert.deepEqual(events.slice(start, start + 6), [2, 2, 2, 2, 2, 1]);
    assert(!invalid && messages.length === 0);
    start = probes;
    failures = 7;
    await until(() => events.length >= start + 9 && messages.length === 2, "outage and recovery");
    assert.deepEqual(events.slice(start, start + 9), [2, 2, 2, 2, 2, 0, 0, 1, 1]);
    assert.deepEqual(messages, [start + 6, start + 8]);
}

async function main() {
    assert(Object.values(os.networkInterfaces()).flat().every((n) => n.internal));
    assert.equal(channel.telegramServerUrl, "http://127.0.0.1:18080");
    for (const port of [80, 3000, 8080, 8082, 13133, 18080]) {
        const server = http.createServer(handle);
        await new Promise((resolve, reject) => server.on("error", reject).listen(port, "127.0.0.1", resolve));
    }
    phase = "connect";
    socket.connect();
    await until(() => socket.connected, phase);
    const fresh = action === "seed";
    assert.equal(await rpc("needSetup"), fresh);
    if (fresh) {
        await rpc("setup", cfg.user, cfg.password);
    }
    await rpc("login", { username: cfg.user, password: cfg.password });
    if (fresh) {
        await seed();
    }
    await until(() => channels?.length === 1, "provider list");
    await validate(cfg.fromFrontend, false);

    if (action === "check") {
        outage = true;
        await sleep(7100);
        assert(!invalid && requests === 0 && states.size === 0);
        await checkPage();
        return;
    }
    if (!fresh) {
        const expected = structuredClone(list);
        for (const { id, frontend, payload } of monitors.filter((m) => m.frontend)) {
            const url = cfg.toFrontend ? frontend : payload.url;
            expected[id].url = url;
            await rpc("editMonitor", { ...payload, ...list[id], url });
        }
        await validate(cfg.toFrontend, false);
        for (const m of Object.values(list)) {
            for (const key of new Set([...Object.keys(m), ...Object.keys(expected[m.id])])) {
                phase = "monitor field changed: " + key;
                assert.deepEqual(m[key], expected[m.id][key]);
            }
        }
    }
    assert(!invalid && requests === 0 && states.size === 0);
    for (const { id } of monitors) {
        await rpc("resumeMonitor", id);
    }
    await validate(cfg.toFrontend, true);
    await exercise();
    for (const { id } of monitors) {
        await rpc("pauseMonitor", id);
    }
    await validate(cfg.toFrontend, false);
    const count = requests;
    outage = true;
    await sleep(1600);
    assert(!invalid && requests === count && messages.length === (fresh ? 0 : 2));
}

main().then(() => {
    process.stdout.write(JSON.stringify({ probes, sends: messages.length }), () => process.exit(0));
}).catch((error) => {
    // Do not log inputs, provider data, or full assertion messages.
    const line = error.stack?.match(/\[eval\]:(\d+):\d+/)?.[1];
    process.stdout.write(JSON.stringify({ error: phase, line }), () => process.exit(0));
});
