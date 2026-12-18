// Executed via stdin credentials in the private Kuma worker, never the live app.
"use strict";

const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { networkInterfaces } = require("node:os");
const { setTimeout: sleep } = require("node:timers/promises");
const { io } = require("socket.io-client");

const cfg = JSON.parse(readFileSync(0, "utf8"));
const socket = io("http://127.0.0.1:3001", {
    transports: ["websocket"], autoConnect: false, reconnection: false,
});
let monitors, channels;
let beats = 0;
let phase = "isolation";
socket.on("monitorList", (value) => { monitors = value; });
socket.on("notificationList", (value) => { channels = value; });
socket.on("heartbeat", () => { beats++; });

async function call(event, ...args) {
    phase = event;
    const result = await new Promise((resolve, reject) => {
        socket.timeout(12000).emit(event, ...args, (err, value) => err ? reject(err) : resolve(value));
    });
    if (event === "needSetup") {
        assert.equal(result, false);
    } else {
        assert.equal(result?.ok, true);
    }
    return result;
}

async function read(frontend) {
    monitors = undefined;
    await call("getMonitorList");
    phase = "paused identities";
    assert.deepEqual(Object.values(monitors).map(m => m.id), cfg.ids);
    for (const m of Object.values(monitors)) {
        assert(!m.active && !m.maintenance && m.type === "http");
        assert.equal(m.method, "GET");
        assert.deepEqual(m.notificationIDList, m.id === 7 ? { "1": true } : {});
    }
    for (const route of cfg.core) {
        const m = monitors[route.id];
        assert.equal(m.name, route.name);
        assert.equal(m.url, frontend ? route.frontend : route.url);
        assert.equal(m.maxretries, 0);
    }
    phase = "registry and channel";
    const spark = monitors[7];
    assert.equal(spark.url, cfg.spark.url);
    assert.equal(spark.name, cfg.spark.name);
    assert(spark.description.split("\n").includes("Ops Board registry ID: " + cfg.spark.id));
    assert.equal(spark.maxretries, 5);
    assert.equal(spark.interval, cfg.interval);
    assert.equal(spark.retryInterval, cfg.interval);
    assert.equal(spark.resendInterval, 0);
    assert.equal(channels.length, 1);
    assert.equal(channels[0].id, 1);
    assert.equal(channels[0].active, true);
    assert.equal(channels[0].isDefault, false);
    assert.deepEqual(JSON.parse(channels[0].config), cfg.channel);
    const page = await call("getStatusPage", "ops-board");
    assert(page.config.published && page.config.title === "Ops Board");
    return structuredClone({ monitors, page: page.config });
}

async function main() {
    assert(Object.values(networkInterfaces()).flat().every(n => n.internal));
    const ready = new Promise((resolve) => socket.once("loginRequired", resolve));
    socket.connect();
    await ready;
    await call("needSetup");
    await call("login", { username: cfg.user, password: cfg.password });
    const deadline = Date.now() + 10000;
    while (!channels && Date.now() < deadline) {
        await sleep(50);
    }
    if (cfg.repoint) {
        const expected = await read(false);
        for (const route of cfg.core) {
            const m = expected.monitors[route.id];
            m.url = route.frontend;
            const ack = await call("editMonitor", m);
            assert.equal(ack.monitorID, route.id);
        }
        const after = await read(true);
        phase = "only platform URLs changed";
        assert.deepEqual(after, expected);
    }
    const current = await read(true);
    phase = "still paused";
    assert.equal(beats, 0);
    return createHash("sha256").update(JSON.stringify(current)).digest("hex");
}

const finish = (data) => process.stdout.write(JSON.stringify(data), () => process.exit(0));
setTimeout(() => finish({ error: "client timeout" }), 60000);
main().then((signature) => finish({ signature })).catch((error) => {
    const line = error.stack?.match(/\[eval\]:(\d+):\d+/)?.[1];
    finish({ error: phase, line });
});
