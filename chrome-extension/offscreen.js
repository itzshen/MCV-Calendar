import { parseDocument } from "./parse.js";
import { isRecord } from "./model.js";
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    const html = isRecord(message) && message["type"] === "parse" ? message["html"] : undefined;
    if (typeof html === "string") {
        sendResponse(parseDocument(new DOMParser().parseFromString(html, "text/html")));
    }
    return false;
});
