const BASE_URL = "https://www.mycourseville.com";
const COURSE_LIST_URL = `${BASE_URL}/?q=courseville&type=course&role=all`;
const COURSES_JSON_URL = `${BASE_URL}/?q=courseville/ajax/cvhomepanel_get_filter`;
const TIMEOUT_MS = 20000;

async function fetchText(url, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(url, {
      credentials: "include",
      signal: controller.signal,
      ...options,
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status} from ${url}`);
    }
    return await response.text();
  } finally {
    clearTimeout(timer);
  }
}

function setStatus(text) {
  document.getElementById("status").textContent = text;
}

async function loadSemesters() {
  const select = document.getElementById("semester");
  const button = document.getElementById("fetch");
  try {
    const html = await fetchText(COURSE_LIST_URL);
    const doc = new DOMParser().parseFromString(html, "text/html");
    const list = doc.querySelector("select#all-yearsem-select");
    const options = list
      ? [...list.querySelectorAll("option")]
          .map((option) => ({
            value: option.value.trim(),
            label: option.textContent.trim() || option.value.trim(),
            selected: option.selected,
          }))
          .filter((option) => option.value)
      : [];
    if (options.length === 0) {
      setStatus("Please log in to MyCourseVille in this Chrome profile, then reopen the popup.");
      return;
    }
    for (const option of options) {
      const el = document.createElement("option");
      el.value = option.value;
      el.textContent = option.label;
      select.appendChild(el);
    }
    const stored = await chrome.storage.local.get("semester");
    const wanted = options.find((o) => o.value === stored.semester)
      || options.find((o) => o.selected)
      || options[0];
    select.value = wanted.value;
    select.disabled = false;
    button.disabled = false;
    setStatus(`Logged in — ${options.length} semester(s) found. Choose a semester and fetch.`);
  } catch (err) {
    setStatus(`Could not reach MyCourseVille: ${err.message}`);
  }
}

async function fetchCourses() {
  const semester = document.getElementById("semester").value;
  const list = document.getElementById("courses");
  list.replaceChildren();
  setStatus(`Fetching courses for ${semester}…`);
  try {
    const text = await fetchText(COURSES_JSON_URL, {
      method: "POST",
      body: new URLSearchParams({ yearsem: semester, role: "all", type: "course" }),
    });
    let payload;
    try {
      payload = JSON.parse(text);
    } catch {
      throw new Error("course list response was not JSON (session may have expired)");
    }
    if (!payload || !Array.isArray(payload.data)) {
      throw new Error("course list response had no 'data' list");
    }
    const names = [];
    for (const item of payload.data) {
      if (!item || typeof item !== "object") continue;
      const courseId = String(item.cv_cid ?? "").trim();
      const title = String(item.title ?? "").trim();
      if (courseId && title) names.push(title);
    }
    for (const name of names) {
      const li = document.createElement("li");
      li.textContent = name;
      list.appendChild(li);
    }
    setStatus(`${names.length} course(s) for ${semester}:`);
  } catch (err) {
    setStatus(`Fetch failed: ${err.message}`);
  }
}

document.getElementById("semester").addEventListener("change", async (event) => {
  await chrome.storage.local.set({ semester: event.target.value });
});
document.getElementById("fetch").addEventListener("click", fetchCourses);
loadSemesters();
