// Service worker: fetch -> sync pipeline, one-shot alarm, badge.
// All durable state is one StoredState object in chrome.storage.local;
// the popup renders from it, so closing the popup mid-run loses nothing.
import { syncCalendar } from "./calendar.js";
import { fetchSnapshot } from "./fetch.js";
import { getStored, isBgMessage, isRecord, msgOf, saveStored } from "./model.js";
const ALARM = "mcv-sync";
const DEFAULT_INTERVAL_MIN = 180;
const RETRY_MS = 15 * 60_000;
const BADGE_WINDOW_MS = 48 * 3_600_000;
let creatingOffscreen;
let pipelineRunning = false;
async function parseHtml(html) {
    if (!(await chrome.offscreen.hasDocument())) {
        creatingOffscreen ??= chrome.offscreen.createDocument({
            url: "offscreen.html",
            reasons: ["DOM_PARSER"],
            justification: "Parse MyCourseVille HTML pages; service workers have no DOMParser.",
        });
        try {
            await creatingOffscreen;
        }
        finally {
            creatingOffscreen = undefined;
        }
    }
    return chrome.runtime.sendMessage({ type: "parse", html });
}
async function badge() {
    const { snapshot } = await getStored();
    const now = Date.now();
    const count = snapshot?.assignments.filter((a) => {
        const due = Date.parse(a.due);
        return due >= now && due <= now + BADGE_WINDOW_MS;
    }).length ?? 0;
    await chrome.action.setBadgeText({ text: count > 99 ? "99+" : count > 0 ? String(count) : "" });
    await chrome.action.setBadgeBackgroundColor({ color: "#d93025" });
}
async function doFetch() {
    await saveStored({ fetchState: { kind: "running", done: 0, total: 0 } });
    try {
        const snapshot = await fetchSnapshot({
            parseHtml,
            onProgress: (done, total) => { void saveStored({ fetchState: { kind: "running", done, total } }); },
        }, false);
        await saveStored({ snapshot, fetchState: { kind: "done" } });
        await badge();
        return true;
    }
    catch (err) {
        await saveStored({ fetchState: { kind: "error", error: msgOf(err) } });
        return false;
    }
}
function tokenOf(result) {
    if (typeof result === "string" && result !== "")
        return result;
    if (isRecord(result) && typeof result["token"] === "string" && result["token"] !== "") {
        return result["token"];
    }
    throw new Error("Google sign-in was cancelled or returned no token.");
}
async function getToken(interactive, forceRefresh = false) {
    if (forceRefresh) {
        try {
            const token = tokenOf(await chrome.identity.getAuthToken({ interactive: false }));
            await chrome.identity.removeCachedAuthToken({ token });
        }
        catch {
            // No cached token to drop; the fresh request below decides the outcome.
        }
    }
    let result;
    try {
        result = await chrome.identity.getAuthToken({ interactive });
    }
    catch (err) {
        throw new Error(`Google sign-in failed: ${msgOf(err)}`);
    }
    return tokenOf(result);
}
async function calRequest(token, method, path, body) {
    const response = await fetch(`https://www.googleapis.com/calendar/v3${path}`, {
        method,
        headers: {
            Authorization: `Bearer ${token}`,
            ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = response.status === 204 ? null : await response.json().catch(() => null);
    return { status: response.status, data };
}
async function doSync(interactive, auto) {
    const stored = await getStored();
    if (stored.snapshot === undefined) {
        await saveStored({
            syncStatus: { kind: "error", at: Date.now(), error: "No fetched snapshot to sync. Run Fetch assignments first." },
        });
        return false;
    }
    await saveStored({ syncStatus: { kind: "running" } });
    try {
        const outcome = await syncCalendar({
            request: calRequest,
            getToken: (wantInteractive) => getToken(wantInteractive),
            refreshToken: async () => getToken(false, true),
            persist: async (state) => { await saveStored({ syncState: state }); },
        }, stored.snapshot, stored.syncState ?? {}, stored.calendarId, interactive);
        await saveStored({
            syncState: outcome.state,
            calendarId: outcome.calendarId,
            syncStatus: {
                kind: "done", at: Date.now(), auto, ...outcome.results,
                snapshotFailures: stored.snapshot.failures.length,
            },
        });
        return true;
    }
    catch (err) {
        await saveStored({ syncStatus: { kind: "error", at: Date.now(), error: msgOf(err) } });
        return false;
    }
}
async function arm() {
    const stored = await getStored();
    const interval = stored.intervalMin ?? DEFAULT_INTERVAL_MIN;
    if (interval === 0) {
        await chrome.alarms.clear(ALARM);
        return;
    }
    const when = stored.nextRunAt ?? Date.now() + interval * 60_000;
    if (stored.nextRunAt === undefined)
        await saveStored({ nextRunAt: when });
    await chrome.alarms.create(ALARM, { when });
}
async function runAuto() {
    if (pipelineRunning)
        return;
    pipelineRunning = true;
    try {
        const stored = await getStored();
        const interval = stored.intervalMin ?? DEFAULT_INTERVAL_MIN;
        if (interval === 0)
            return;
        const now = Date.now();
        await saveStored({ nextRunAt: now + interval * 60_000 });
        const ok = (await doFetch()) && (await doSync(false, true));
        if (!ok)
            await saveStored({ nextRunAt: now + RETRY_MS });
    }
    finally {
        pipelineRunning = false;
        await arm();
    }
}
async function setIntervalMin(minutes) {
    if (minutes === 0) {
        await saveStored({ intervalMin: 0, nextRunAt: undefined });
        await chrome.alarms.clear(ALARM);
        return;
    }
    await saveStored({ intervalMin: minutes, nextRunAt: Date.now() + minutes * 60_000 });
    await arm();
}
async function startup() {
    const stored = await getStored();
    const interval = stored.intervalMin ?? DEFAULT_INTERVAL_MIN;
    if (interval > 0 && stored.nextRunAt !== undefined && stored.nextRunAt <= Date.now()) {
        await runAuto(); // missed while Chrome was closed: catch up now
        return;
    }
    await arm();
    await badge();
}
chrome.runtime.onInstalled.addListener(() => {
    void (async () => {
        if ((await getStored()).intervalMin === undefined) {
            await saveStored({ intervalMin: DEFAULT_INTERVAL_MIN });
        }
        await startup();
    })();
});
chrome.runtime.onStartup.addListener(() => { void startup(); });
chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === ALARM)
        void runAuto();
});
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!isBgMessage(message))
        return false;
    void (async () => {
        try {
            switch (message.type) {
                case "fetchAssignments":
                    await doFetch();
                    break;
                case "syncCalendar":
                    await doSync(message.interactive, false);
                    break;
                case "setInterval":
                    await setIntervalMin(message.minutes);
                    break;
            }
            sendResponse({ ok: true });
        }
        catch (err) {
            sendResponse({ ok: false, error: msgOf(err) });
        }
    })();
    return true;
});
