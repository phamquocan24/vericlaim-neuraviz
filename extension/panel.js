const ACADEMIC_DOMAINS = [
  "arxiv.org",
  "openreview.net",
  "aclanthology.org",
  "pubmed.ncbi.nlm.nih.gov",
  "ncbi.nlm.nih.gov",
  "pmc.ncbi.nlm.nih.gov",
  "ieeexplore.ieee.org",
  "link.springer.com",
  "springer.com",
  "sciencedirect.com",
  "biorxiv.org",
  "medrxiv.org",
  "nature.com",
  "science.org",
  "dl.acm.org",
  "proceedings.neurips.cc",
  "proceedings.mlr.press",
  "semanticscholar.org",
  "plos.org",
  "mdpi.com",
  "frontiersin.org",
  "tandfonline.com",
  "onlinelibrary.wiley.com",
  "researchgate.net",
  "ssrn.com",
  "huggingface.co"
];

let resolvedTargetUrl = null;

function isPrivateHost(host) {
  return /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|0\.0\.0\.0|\[::1\])/i.test(host);
}

function isAcademicDomain(hostname, pathname) {
  const host = hostname.toLowerCase();
  if (host === "huggingface.co") {
    return pathname.startsWith("/papers");
  }
  return ACADEMIC_DOMAINS.some((d) => host === d || host.endsWith("." + d));
}

function autoResolveUrl(rawUrl, metaPdfUrl) {
  if (metaPdfUrl && /^https?:\/\//i.test(metaPdfUrl)) {
    return { url: metaPdfUrl, resolved: metaPdfUrl !== rawUrl };
  }
  const arxivAbs = rawUrl.match(/^https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|html)\/([^/?#]+)/i);
  if (arxivAbs) {
    const id = arxivAbs[1].replace(/\.pdf$/i, "");
    return { url: `https://arxiv.org/pdf/${id}.pdf`, resolved: true };
  }
  const arxivPdf = rawUrl.match(/^https?:\/\/(?:www\.)?arxiv\.org\/pdf\/([^/?#]+)/i);
  if (arxivPdf && !/\.pdf$/i.test(rawUrl)) {
    return { url: `${rawUrl}.pdf`, resolved: true };
  }
  const openReview = rawUrl.match(/^https?:\/\/(?:www\.)?openreview\.net\/forum\?id=([^&#]+)/i);
  if (openReview) {
    return { url: `https://openreview.net/pdf?id=${openReview[1]}`, resolved: true };
  }
  const bioRxiv = rawUrl.match(/^https?:\/\/(?:www\.)?(bio|med)rxiv\.org\/content\/([^?#]+?)(?:\.full)?$/i);
  if (bioRxiv && !/\.pdf$/i.test(rawUrl)) {
    return { url: `https://www.${bioRxiv[1]}rxiv.org/content/${bioRxiv[2]}.full.pdf`, resolved: true };
  }
  return { url: rawUrl, resolved: false };
}

async function inspectAcademicMeta(tabId) {
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId },
      func: () => {
        const titleMeta = document.querySelector('meta[name="citation_title"]');
        const pdfMeta = document.querySelector('meta[name="citation_pdf_url"]');
        return {
          hasCitationTitle: Boolean(titleMeta && titleMeta.content),
          citationPdfUrl: pdfMeta ? pdfMeta.content : null
        };
      }
    });
    return (results && results[0] && results[0].result) || { hasCitationTitle: false, citationPdfUrl: null };
  } catch (_) {
    return { hasCitationTitle: false, citationPdfUrl: null };
  }
}

function setGuardrailMessage(msg) {
  const bar = document.getElementById("guardrailNotice");
  if (msg) {
    bar.textContent = msg;
    bar.style.display = "block";
  } else {
    bar.textContent = "";
    bar.style.display = "none";
  }
}

async function refreshActiveTab() {
  const urlEl = document.getElementById("tabUrl");
  const btn = document.getElementById("scanTabBtn");
  const badge = document.getElementById("resolvedBadge");
  badge.style.display = "none";
  resolvedTargetUrl = null;

  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.url) {
      urlEl.textContent = "No active tab";
      btn.disabled = true;
      setGuardrailMessage("Open a scientific paper or PDF tab, or upload a file directly below.");
      return;
    }

    let parsed;
    try {
      parsed = new URL(tab.url);
    } catch (_) {
      urlEl.textContent = tab.url;
      btn.disabled = true;
      setGuardrailMessage("The current tab is not a valid paper URL. Open a paper or upload a file directly.");
      return;
    }

    urlEl.textContent = tab.url;
    urlEl.title = tab.url;

    // Block chrome://, edge://, about:, file://, localhost/private IPs
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      btn.disabled = true;
      setGuardrailMessage(`Current page (${parsed.protocol.replace(":", "")}) is not a scientific paper or PDF file. Open a paper or upload a file directly.`);
      return;
    }
    if (isPrivateHost(parsed.hostname)) {
      btn.disabled = true;
      setGuardrailMessage(`Blocked local/private URL (${parsed.hostname}) for SSRF protection. Use Choose File below to upload from your computer.`);
      return;
    }

    const isDirectPdf = /\.pdf($|\?)/i.test(parsed.pathname) || /\/pdf\//i.test(parsed.pathname);
    const isAcademic = isAcademicDomain(parsed.hostname, parsed.pathname);

    let meta = { hasCitationTitle: false, citationPdfUrl: null };
    if (!isDirectPdf) {
      meta = await inspectAcademicMeta(tab.id);
    }

    if (!isDirectPdf && !isAcademic && !meta.hasCitationTitle) {
      btn.disabled = true;
      setGuardrailMessage(
        `Current page (${parsed.hostname}) is not a scientific paper or PDF file. Open an academic paper (arXiv, OpenReview, IEEE, PubMed...) or upload a file directly.`
      );
      return;
    }

    const resolved = autoResolveUrl(tab.url, meta.citationPdfUrl);
    resolvedTargetUrl = resolved.url;
    if (resolved.resolved) {
      badge.style.display = "inline-block";
      badge.title = `Auto-resolved to PDF: ${resolved.url}`;
    }
    setGuardrailMessage(null);
    btn.disabled = false;
  } catch (err) {
    urlEl.textContent = "Unable to read active tab";
    btn.disabled = true;
    setGuardrailMessage("Unable to read the active tab. You can still upload a file directly below.");
  }
}

const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";
let backendOrigin = (localStorage.getItem("vericlaim_backend_url") || DEFAULT_BACKEND_URL).replace(/\/+$/, "");
let isAuditRunning = false;

function applyBackendUrl(url) {
  try {
    const u = new URL(url);
    if (u.protocol !== "http:" && u.protocol !== "https:") return;
    backendOrigin = u.origin;
    localStorage.setItem("vericlaim_backend_url", backendOrigin);
    document.getElementById("appFrame").src = backendOrigin;
    document.getElementById("serverUrlInput").value = backendOrigin;
  } catch (_) {}
}

document.getElementById("serverUrlInput").value = backendOrigin;
if (backendOrigin !== DEFAULT_BACKEND_URL) {
  document.getElementById("appFrame").src = backendOrigin;
}

document.getElementById("serverCfgBtn").addEventListener("click", () => {
  const bar = document.getElementById("serverBar");
  bar.style.display = bar.style.display === "flex" ? "none" : "flex";
});

document.getElementById("saveServerBtn").addEventListener("click", () => {
  const val = document.getElementById("serverUrlInput").value.trim();
  if (val) applyBackendUrl(val);
  document.getElementById("serverBar").style.display = "none";
});

document.getElementById("presetLocalBtn").addEventListener("click", () => {
  applyBackendUrl("http://127.0.0.1:8000");
  document.getElementById("serverBar").style.display = "none";
});

document.getElementById("presetRenderBtn").addEventListener("click", () => {
  applyBackendUrl("https://vericlaim-neuraviz.onrender.com");
  document.getElementById("serverBar").style.display = "none";
});

document.getElementById("scanTabBtn").addEventListener("click", () => {
  if (!resolvedTargetUrl || isAuditRunning) return;
  const frame = document.getElementById("appFrame");
  frame.contentWindow.postMessage(
    { type: "VERICLAIM_AUDIT_URL", url: resolvedTargetUrl },
    backendOrigin
  );
});

window.addEventListener("message", (event) => {
  if (event.origin !== backendOrigin) return;
  if (!event.data || event.data.type !== "VERICLAIM_PROGRESS") return;

  const track = document.getElementById("progressTrack");
  const fill = document.getElementById("progressFill");
  const btn = document.getElementById("scanTabBtn");
  const { active, percent } = event.data;

  isAuditRunning = Boolean(active);
  if (active) {
    const pct = Math.min(100, Math.max(5, Math.round(percent || 5)));
    track.style.display = "block";
    fill.style.width = `${pct}%`;
    btn.disabled = true;
    btn.textContent = `Scanning ${pct}%...`;
  } else {
    fill.style.width = "100%";
    setTimeout(() => {
      track.style.display = "none";
      fill.style.width = "0%";
    }, 350);
    btn.textContent = "Scan Current Paper";
    btn.disabled = !resolvedTargetUrl;
  }
});

chrome.tabs.onActivated.addListener(refreshActiveTab);
chrome.tabs.onUpdated.addListener((_tabId, changeInfo) => {
  if (changeInfo.url || changeInfo.status === "complete") {
    refreshActiveTab();
  }
});

refreshActiveTab();
