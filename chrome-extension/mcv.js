// Shared MCV endpoints and fetch helper (mirror of fetch.py constants/Client).

export const BASE_URL = "https://www.mycourseville.com";
export const COURSE_LIST_URL = `${BASE_URL}/?q=courseville&type=course&role=all`;
export const COURSES_JSON_URL = `${BASE_URL}/?q=courseville/ajax/cvhomepanel_get_filter`;
export const LOADMORE_URL = `${BASE_URL}/?q=courseville/ajax/loadmoreassignmentrows`;
export const TIMEOUT_MS = 20000;

export function assignmentUrl(courseId) {
  return `${BASE_URL}/?q=courseville/course/${courseId}/assignment`;
}

export async function fetchText(url, options = {}) {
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
