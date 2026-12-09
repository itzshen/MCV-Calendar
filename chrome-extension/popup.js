async function pingBackground() {
  const status = document.getElementById("status");
  try {
    const response = await chrome.runtime.sendMessage({ type: "ping" });
    status.textContent = response && response.ok
      ? `Background OK (storage round-trip at ${new Date(response.pingAt).toLocaleTimeString()}).`
      : "Background responded without storage confirmation.";
  } catch (err) {
    status.textContent = `Background unreachable: ${err.message}`;
  }
}

pingBackground();
