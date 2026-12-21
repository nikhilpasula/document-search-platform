(function () {
  "use strict";

  const MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024;
  let isUploading = false;

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function statusLabel(status) {
    if (status === "COMPLETED") return "Indexed";
    if (status === "FAILED") return "Failed";
    return "Processing";
  }

  function statusClass(status) {
    if (status === "COMPLETED") return "badge-completed";
    if (status === "FAILED") return "badge-failed";
    return "badge-processing";
  }

  function createDocumentRow(doc) {
    const row = document.createElement("div");
    row.className = "doc-row";

    const nameLink = document.createElement("a");
    nameLink.className = "doc-name";
    nameLink.href = `/documents/${encodeURIComponent(doc.document_id)}`;
    nameLink.textContent = doc.filename || doc.document_id;

    const sizeSpan = document.createElement("span");
    sizeSpan.className = "doc-size";
    sizeSpan.textContent = formatBytes(doc.file_size);

    const badge = document.createElement("span");
    badge.className = `badge ${statusClass(doc.status)}`;
    badge.textContent = statusLabel(doc.status);

    const actionEl = document.createElement(doc.status === "COMPLETED" ? "a" : "span");
    if (doc.status === "COMPLETED") {
      actionEl.className = "text-link";
      actionEl.href = `/api/documents/${encodeURIComponent(doc.document_id)}/download`;
      actionEl.textContent = "Download";
    } else {
      actionEl.className = "muted";
      actionEl.textContent = "—";
    }

    row.appendChild(nameLink);
    row.appendChild(sizeSpan);
    row.appendChild(badge);
    row.appendChild(actionEl);
    return row;
  }

  function renderDocumentList(container, documents, limit) {
    container.textContent = "";
    const list = typeof limit === "number" ? documents.slice(0, limit) : documents;
    if (!list.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "No documents uploaded yet.";
      container.appendChild(empty);
      return;
    }
    list.forEach((doc) => container.appendChild(createDocumentRow(doc)));
  }

  async function loadDocuments(containerId, limit) {
    const container = document.getElementById(containerId);
    if (!container) return;

    try {
      const res = await fetch("/api/documents");
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || "Failed to load documents.");
      }

      const totalEl = document.getElementById("stat-total");
      const completedEl = document.getElementById("stat-completed");
      const failedEl = document.getElementById("stat-failed");
      if (totalEl) totalEl.textContent = String(data.total ?? 0);
      if (completedEl) completedEl.textContent = String(data.completed ?? 0);
      if (failedEl) failedEl.textContent = String(data.failed ?? 0);

      renderDocumentList(container, data.documents || [], limit);
    } catch (err) {
      container.textContent = "";
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = err.message || "Unable to load documents.";
      container.appendChild(p);
    }
  }

  function showUploadStatus(message, type) {
    const banner = document.getElementById("upload-status");
    if (!banner) return;
    banner.textContent = message;
    banner.className = `status-banner ${type}`;
  }

  async function handleFileUpload(file) {
    if (!file || isUploading) return;

    const lowerName = (file.name || "").toLowerCase();
    if (!lowerName.endsWith(".pdf") && !lowerName.endsWith(".txt")) {
      showUploadStatus("Unsupported file type. Please select a PDF or TXT file.", "error");
      return;
    }
    if (file.size === 0) {
      showUploadStatus("Selected file is empty.", "error");
      return;
    }
    if (file.size > MAX_FILE_SIZE_BYTES) {
      showUploadStatus("File exceeds the maximum allowed size of 5 MB.", "error");
      return;
    }

    const dropzone = document.getElementById("dropzone");
    const browseBtn = document.getElementById("browse-btn");
    const fileInput = document.getElementById("file-input");

    isUploading = true;
    if (dropzone) dropzone.classList.add("disabled");
    if (browseBtn) browseBtn.disabled = true;
    showUploadStatus(`Uploading and indexing "${file.name}"...`, "info");

    try {
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch("/api/upload", {
        method: "POST",
        body: formData,
      });
      const data = await res.json();

      if (!res.ok) {
        showUploadStatus(data.error || "Upload failed.", "error");
      } else {
        showUploadStatus(`${data.message}: ${data.filename}`, "success");
      }
      await loadDocuments("recent-documents-list", 5);
    } catch (_err) {
      showUploadStatus("Network error while uploading document.", "error");
    } finally {
      isUploading = false;
      if (dropzone) dropzone.classList.remove("disabled");
      if (browseBtn) browseBtn.disabled = false;
      if (fileInput) fileInput.value = "";
    }
  }

  function initHomePage() {
    const dropzone = document.getElementById("dropzone");
    const fileInput = document.getElementById("file-input");
    const browseBtn = document.getElementById("browse-btn");
    const searchForm = document.getElementById("search-form");
    const searchInput = document.getElementById("search-input");
    const searchBtn = document.getElementById("search-btn");
    const clearBtn = document.getElementById("clear-search-btn");
    const resultsBox = document.getElementById("search-results");

    loadDocuments("recent-documents-list", 5);

    if (browseBtn && fileInput) {
      browseBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        fileInput.click();
      });
    }

    if (dropzone && fileInput) {
      dropzone.addEventListener("click", () => fileInput.click());
      dropzone.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          fileInput.click();
        }
      });
      dropzone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropzone.classList.add("dragover");
      });
      dropzone.addEventListener("dragleave", () => {
        dropzone.classList.remove("dragover");
      });
      dropzone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropzone.classList.remove("dragover");
        if (e.dataTransfer && e.dataTransfer.files.length) {
          handleFileUpload(e.dataTransfer.files[0]);
        }
      });
      fileInput.addEventListener("change", () => {
        if (fileInput.files.length) {
          handleFileUpload(fileInput.files[0]);
        }
      });
    }

    if (clearBtn && resultsBox && searchInput) {
      clearBtn.addEventListener("click", () => {
        searchInput.value = "";
        resultsBox.classList.add("hidden");
        resultsBox.textContent = "";
        clearBtn.classList.add("hidden");
      });
    }

    if (searchForm && searchInput && resultsBox) {
      searchForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const query = searchInput.value.trim();
        if (!query) return;

        searchBtn.disabled = true;
        resultsBox.classList.remove("hidden");
        resultsBox.textContent = "Searching...";
        if (clearBtn) clearBtn.classList.remove("hidden");

        try {
          const res = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
          const data = await res.json();
          resultsBox.textContent = "";

          if (!res.ok) {
            const errEl = document.createElement("p");
            errEl.className = "muted";
            errEl.textContent = data.error || "Search failed.";
            resultsBox.appendChild(errEl);
            return;
          }

          if (!data.documents || data.documents.length === 0) {
            const noMatch = document.createElement("p");
            noMatch.className = "muted";
            noMatch.textContent = data.message || "No matching documents found.";
            resultsBox.appendChild(noMatch);
            return;
          }

          const heading = document.createElement("p");
          heading.className = "muted";
          heading.textContent = `Found ${data.total_results} matching document(s) for "${data.query}":`;
          resultsBox.appendChild(heading);

          data.documents.forEach((doc) => {
            const item = document.createElement("div");
            item.className = "result-item";

            const header = document.createElement("div");
            header.className = "result-header";

            const link = document.createElement("a");
            link.className = "doc-name";
            link.href = `/documents/${encodeURIComponent(doc.document_id)}`;
            link.textContent = doc.filename;

            const dl = document.createElement("a");
            dl.className = "text-link";
            dl.href = `/api/documents/${encodeURIComponent(doc.document_id)}/download`;
            dl.textContent = "Download";

            header.appendChild(link);
            header.appendChild(dl);

            const snippet = document.createElement("p");
            snippet.className = "result-snippet";
            snippet.textContent = doc.snippet || "";

            item.appendChild(header);
            item.appendChild(snippet);
            resultsBox.appendChild(item);
          });
        } catch (_err) {
          resultsBox.textContent = "Network error while searching.";
        } finally {
          searchBtn.disabled = false;
        }
      });
    }
  }

  async function initDetailsPage() {
    const container = document.getElementById("document-details-container");
    const docId = document.body.dataset.documentId;
    if (!container || !docId) return;

    try {
      const res = await fetch(`/api/documents/${encodeURIComponent(docId)}`);
      const doc = await res.json();
      container.textContent = "";

      if (!res.ok) {
        const p = document.createElement("p");
        p.className = "muted";
        p.textContent = doc.error || "Document not found.";
        container.appendChild(p);
        return;
      }

      const header = document.createElement("div");
      header.className = "section-header";

      const title = document.createElement("h1");
      title.textContent = doc.filename || doc.document_id;

      header.appendChild(title);
      if (doc.status === "COMPLETED") {
        const dlBtn = document.createElement("a");
        dlBtn.className = "btn btn-primary";
        dlBtn.href = `/api/documents/${encodeURIComponent(doc.document_id)}/download`;
        dlBtn.textContent = "Download Original";
        header.appendChild(dlBtn);
      }

      const meta = document.createElement("div");
      meta.className = "meta-grid";
      const metaFields = [
        ["Document ID", doc.document_id],
        ["Type", (doc.file_type || "").toUpperCase()],
        ["Size", formatBytes(doc.file_size)],
        ["Status", statusLabel(doc.status)],
        ["Uploaded (UTC)", doc.uploaded_at],
      ];
      metaFields.forEach(([label, val]) => {
        const cell = document.createElement("div");
        const strong = document.createElement("strong");
        strong.textContent = `${label}: `;
        const span = document.createElement("span");
        span.textContent = val || "—";
        cell.appendChild(strong);
        cell.appendChild(span);
        meta.appendChild(cell);
      });

      container.appendChild(header);
      container.appendChild(meta);

      if (doc.error_message) {
        const errBanner = document.createElement("div");
        errBanner.className = "status-banner error";
        errBanner.textContent = `Processing error: ${doc.error_message}`;
        container.appendChild(errBanner);
      }

      const previewHeading = document.createElement("h2");
      previewHeading.textContent = "Extracted Text Preview";
      const preview = document.createElement("pre");
      preview.className = "preview-box";
      preview.textContent = doc.extracted_text || "No extracted text available.";

      container.appendChild(previewHeading);
      container.appendChild(preview);
    } catch (_err) {
      container.textContent = "Unable to load document details.";
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    const page = document.body.dataset.page;
    if (page === "home") {
      initHomePage();
    } else if (page === "documents") {
      loadDocuments("all-documents-list");
    } else if (page === "details") {
      initDetailsPage();
    }
  });
})();
