// Shared types. Everything untrusted (JSON, storage, messages) is narrowed
// into these shapes at the boundary; the rest of the code never re-checks.
export function isRecord(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
}
export function isBgMessage(value) {
    if (!isRecord(value))
        return false;
    switch (value["type"]) {
        case "fetchAssignments":
            return true;
        case "syncCalendar":
            return typeof value["interactive"] === "boolean";
        case "setInterval":
            return typeof value["minutes"] === "number";
        default:
            return false;
    }
}
export function msgOf(err) {
    return err instanceof Error ? err.message : String(err);
}
export async function getStored() {
    const wrap = await chrome.storage.local.get("state");
    return wrap.state ?? {};
}
// Saves are serialized: progress callbacks fire without awaiting, and a
// read-modify-write racing another save would clobber the newer patch.
let saveChain = Promise.resolve();
export function saveStored(patch) {
    const run = saveChain.then(async () => {
        const next = { ...(await getStored()), ...patch };
        await chrome.storage.local.set({ state: next });
    });
    saveChain = run.then(() => undefined, () => undefined);
    return run;
}
