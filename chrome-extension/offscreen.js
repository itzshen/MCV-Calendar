import { assignmentPageFromDocument } from "./parse.js";

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.type !== "parsePage") {
    return false;
  }
  const doc = new DOMParser().parseFromString(message.html, "text/html");
  sendResponse(assignmentPageFromDocument(doc));
  return false;
});
