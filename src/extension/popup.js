const RECEIVER_URL = "http://127.0.0.1:18765/mcv-session";
const TOKEN = "mcv-sync-chrome-helper";
const SESSION_COOKIE_NAME = "SESSeb912a58562fbbdf6ad5e9a19524d1c0";

async function findMcvCookies() {
  const queries = [
    { url: "https://www.mycourseville.com/" },
    { domain: "mycourseville.com" },
    { domain: "www.mycourseville.com" },
  ];
  const byKey = new Map();
  for (const query of queries) {
    let cookies = [];
    try {
      cookies = await chrome.cookies.getAll(query);
    } catch (err) {
      cookies = [];
    }
    for (const cookie of cookies) {
      byKey.set(`${cookie.name}|${cookie.domain}|${cookie.path}`, cookie);
    }
  }
  try {
    const exact = await chrome.cookies.get({
      url: "https://www.mycourseville.com/",
      name: SESSION_COOKIE_NAME,
    });
    if (exact) {
      byKey.set(`${exact.name}|${exact.domain}|${exact.path}`, exact);
    }
  } catch (err) {
    // Exact lookup is a diagnostic fallback; absence is not fatal.
  }
  return [...byKey.values()];
}

async function diagnoseSession() {
  try {
    const response = await fetch(
      "https://www.mycourseville.com/?q=courseville&type=course&role=all",
      { credentials: "include" }
    );
    const text = await response.text();
    if (text.includes("all-yearsem-select")) {
      return (
        "Extension fetch sees a logged-in page: this profile DOES have a session, " +
        "but cookies.getAll returned none."
      );
    }
    return `Extension fetch got a non-logged-in page (HTTP ${response.status}): this profile is not logged in.`;
  } catch (err) {
    return "Extension fetch failed (network or permission error).";
  }
}

function isUnexpired(cookie, nowSeconds) {
  return !cookie.expirationDate || cookie.expirationDate > nowSeconds;
}

function pickSessionCookie(cookies) {
  const nowSeconds = Date.now() / 1000;
  const candidates = cookies.filter(
    (c) => c.name.startsWith("SESS") && c.value && isUnexpired(c, nowSeconds)
  );
  candidates.sort((a, b) => {
    const aWww = a.domain === "www.mycourseville.com" ? 0 : 1;
    const bWww = b.domain === "www.mycourseville.com" ? 0 : 1;
    if (aWww !== bWww) return aWww - bWww;
    return (b.expirationDate || 0) - (a.expirationDate || 0);
  });
  return candidates[0] || null;
}

function describeCookies(cookies) {
  if (cookies.length === 0) {
    return "Found 0 cookies for mycourseville.com in this profile.";
  }
  const nowSeconds = Date.now() / 1000;
  const parts = cookies.map((c) => {
    const state = isUnexpired(c, nowSeconds) ? "unexpired" : "expired";
    return `${c.name} @${c.domain} (${state})`;
  });
  return `Found ${cookies.length} cookie(s) for mycourseville.com: ${parts.join(", ")}`;
}

async function sendSessionCookie() {
  const status = document.getElementById("status");
  status.textContent = "Looking for the MCV session cookie...";
  const cookies = await findMcvCookies();
  const cookie = pickSessionCookie(cookies);
  if (!cookie) {
    status.textContent =
      "No unexpired SESS cookie. " +
      describeCookies(cookies) +
      " " +
      (await diagnoseSession());
    return;
  }
  try {
    const response = await fetch(RECEIVER_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-MCVSync-Token": TOKEN,
      },
      body: JSON.stringify({ name: cookie.name, value: cookie.value }),
    });
    if (!response.ok) {
      throw new Error(`receiver responded ${response.status}`);
    }
    status.textContent = "Sent. You can close this popup.";
  } catch (err) {
    status.textContent =
      "Could not reach the mcv-sync receiver. Run a live mcv-sync command first, then click again.";
  }
}

document.getElementById("send").addEventListener("click", sendSessionCookie);
