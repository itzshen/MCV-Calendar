chrome.runtime.onInstalled.addListener(async () => {
  await chrome.storage.local.set({ pingAt: null });
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.type !== "ping") {
    return false;
  }
  (async () => {
    const pingAt = Date.now();
    await chrome.storage.local.set({ pingAt });
    const stored = await chrome.storage.local.get("pingAt");
    sendResponse({ ok: stored.pingAt === pingAt, pingAt: stored.pingAt });
  })();
  return true;
});
