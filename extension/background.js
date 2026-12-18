// Open VeriClaim Side Panel directly when clicking the toolbar icon
chrome.sidePanel
  .setPanelBehavior({ openPanelOnActionClick: true })
  .catch((err) => console.error("Failed to set sidePanel behavior:", err));
