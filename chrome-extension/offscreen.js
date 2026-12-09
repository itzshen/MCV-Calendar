import {
  assignmentPageFromDocument, currentSemesterFromDocument, semestersFromDocument,
} from "./parse.js";

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message) {
    return false;
  }
  if (message.type === "parsePage") {
    const doc = new DOMParser().parseFromString(message.html, "text/html");
    sendResponse(assignmentPageFromDocument(doc));
    return false;
  }
  if (message.type === "parseSemesters") {
    const doc = new DOMParser().parseFromString(message.html, "text/html");
    sendResponse({
      semesters: semestersFromDocument(doc),
      current: currentSemesterFromDocument(doc),
    });
    return false;
  }
  return false;
});
