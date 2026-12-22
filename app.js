"use strict";

const byId = id => document.getElementById(id);
let folders = {};

function youtubePopup(mode, base, key) {
    const allowed = ["https://www.youtube.com", "https://youtube.com", "https://m.youtube.com",
        "https://music.youtube.com", "https://youtu.be"];
    if (!allowed.includes(location.origin)) {
        alert("Open a YouTube video first.");
        return;
    }

    const previous = document.getElementById("mangofetch-status-box");
    if (previous) {
        previous.dispatchEvent(new Event("mangofetch-dismiss"));
        previous.remove();
    }
    const controller = new AbortController();
    const host = document.createElement("div");
    host.id = "mangofetch-status-box";
    Object.assign(host.style, {
        position: "fixed", right: "20px", top: "68px", zIndex: "2147483647",
        width: "min(310px, calc(100vw - 40px))", pointerEvents: "none"
    });
    const shadow = host.attachShadow({mode: "closed"});
    const panel = document.createElement("div");
    Object.assign(panel.style, {
        boxSizing: "border-box", padding: "12px 14px", borderRadius: "10px",
        background: "rgba(24, 24, 24, 0.94)", color: "white", font: "13px/1.45 Arial, sans-serif",
        boxShadow: "0 3px 14px rgba(0,0,0,0.28)", pointerEvents: "auto"
    });
    panel.setAttribute("role", "status");
    panel.setAttribute("aria-live", "polite");

    const header = document.createElement("div");
    Object.assign(header.style, {
        display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px",
        marginBottom: "5px"
    });
    const title = document.createElement("strong");
    title.textContent = "MangoFetch " + (mode === "audio" ? "MP3" : "Video");
    title.style.color = "rgb(255, 184, 61)";
    const close = document.createElement("button");
    close.textContent = "×";
    close.type = "button";
    close.setAttribute("aria-label", "Dismiss MangoFetch status");
    Object.assign(close.style, {
        background: "transparent", color: "white", border: "0", fontSize: "20px",
        lineHeight: "1", cursor: "pointer", padding: "0 3px"
    });
    const status = document.createElement("div");
    status.textContent = "Sending download request…";
    const detail = document.createElement("div");
    Object.assign(detail.style, {
        color: "rgb(195, 195, 195)", fontSize: "12px", overflowWrap: "anywhere"
    });
    const progress = document.createElement("progress");
    progress.max = 100;
    progress.hidden = true;
    Object.assign(progress.style, {width: "100%", height: "5px", marginTop: "7px",
        accentColor: "rgb(255, 184, 61)"});
    header.append(title, close);
    panel.append(header, status, detail, progress);
    shadow.append(panel);
    document.documentElement.append(host);

    function dismiss() {
        controller.abort();
        host.remove();
    }
    host.addEventListener("mangofetch-dismiss", dismiss, {once: true});
    close.addEventListener("click", dismiss);

    async function request(path, options = {}) {
        const response = await fetch(base + path, {
            ...options, mode: "cors", credentials: "omit", redirect: "error", cache: "no-store",
            referrerPolicy: "no-referrer", targetAddressSpace: "loopback", signal: controller.signal,
            headers: {"X-MangoFetch-Key": key, ...(options.headers || {})}
        });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || "Request failed (" + response.status + ")");
        }
        return data;
    }

    function render(job) {
        const labels = {queued: "Download queued", downloading: "Downloading",
            completed: "Download complete", failed: "Download failed"};
        status.textContent = labels[job.state] +
            (job.position ? " (" + job.position + " of " + job.total + ")" : "");
        const match = job.message.match(/\[download\]\s+([\d.]+)%/);
        progress.hidden = !match || job.state !== "downloading";
        if (match) {
            progress.value = Math.min(100, Number(match[1]));
        }
        detail.textContent = job.state === "completed" ? "" : job.message.slice(0, 200);
        detail.title = job.message;
        if (job.state === "completed") {
            status.style.color = "rgb(158, 222, 174)";
        } else if (job.state === "failed") {
            status.style.color = "rgb(255, 149, 130)";
        }
    }

    async function run() {
        try {
            const queued = await request("/api/download", {
                method: "POST", headers: {"Content-Type": "application/json"},
                body: JSON.stringify({url: location.href, mode})
            });
            while (!controller.signal.aborted) {
                const job = await request("/api/status?id=" + encodeURIComponent(queued.id));
                render(job);
                if (job.state === "completed" || job.state === "failed") {
                    setTimeout(dismiss, job.state === "completed" ? 8000 : 15000);
                    return;
                }
                await new Promise(resolve => setTimeout(resolve, 750));
            }
        } catch (error) {
            if (controller.signal.aborted) {
                return;
            }
            status.textContent = "MangoFetch error";
            status.style.color = "rgb(255, 149, 130)";
            progress.hidden = true;
            detail.textContent = error instanceof TypeError
                ? "Check that MangoFetch is running and allow YouTube's loopback network access if prompted."
                : error.message;
            setTimeout(dismiss, 15000);
        }
    }
    run();
}

function bookmarklet(mode) {
    const source = "void (" + youtubePopup.toString() + ")(" + [
        mode, location.origin, document.body.dataset.token
    ].map(value => JSON.stringify(value)).join(",") + ")";
    return "javascript:" + encodeURIComponent(source);
}

for (const mode of ["video", "audio"]) {
    const link = byId(mode);
    link.href = bookmarklet(mode);
    link.addEventListener("click", event => {
        event.preventDefault();
        byId("copy-message").textContent = "Drag the link into the bookmarks bar, or use Copy bookmark.";
    });
}

for (const button of document.querySelectorAll("[data-copy]")) {
    button.addEventListener("click", async () => {
        const code = byId(button.dataset.copy).href;
        try {
            await navigator.clipboard.writeText(code);
            byId("copy-message").textContent =
                "Copied. Create or edit a bookmark and paste the code in its URL field.";
        } catch {
            prompt("Copy this code to a bookmark's URL field:", code);
        }
    });
}

async function getJSON(url, options) {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) {
        throw new Error(data.error || "Request failed (" + response.status + ")");
    }
    return data;
}

function showJob() {
    byId("setup").hidden = true;
    byId("download").hidden = false;
}

function showError(error) {
    byId("state").textContent = "Download failed";
    byId("state").className = "failed";
    byId("message").textContent = error.message || String(error);
    byId("progress").hidden = true;
    byId("position").textContent = "";
}

function render(job) {
    const labels = {
        queued: "Download queued",
        downloading: "Downloading",
        completed: "Download complete",
        failed: "Download failed"
    };
    byId("mode").textContent = job.mode === "audio" ? "MP3 AUDIO" : "BEST VIDEO";
    byId("state").textContent = labels[job.state];
    byId("state").className = job.state;
    byId("position").textContent = job.position ? "Download " + job.position + " of " + job.total : "";
    byId("message").textContent = job.message;
    byId("destination").textContent = folders[job.mode + "_path"]
        ? "Save to " + folders[job.mode + "_path"] : "";

    const match = job.message.match(/\[download\]\s+([\d.]+)%/);
    byId("progress").hidden = !match || job.state !== "downloading";
    if (match) {
        byId("bar").style.width = Math.min(100, Number(match[1])) + "%";
    }
}

async function poll(jobId) {
    while (true) {
        try {
            const job = await getJSON("/api/status?id=" + encodeURIComponent(jobId));
            render(job);
            if (job.state === "completed" || job.state === "failed") {
                return;
            }
        } catch (error) {
            showError(error);
            return;
        }
        await new Promise(resolve => setTimeout(resolve, 750));
    }
}

async function start() {
    try {
        folders = await getJSON("/api/config");
        byId("video-path").textContent = folders.video_path;
        byId("audio-path").textContent = folders.audio_path;
    } catch (error) {
        byId("copy-message").textContent = error.message;
    }
    const request = new URLSearchParams(location.hash.slice(1));
    const existing = new URLSearchParams(location.search).get("job");
    if (request.has("url")) {
        showJob();
        history.replaceState(null, "", "/");
        try {
            const data = await getJSON("/api/download", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({
                    url: request.get("url"),
                    mode: request.get("mode"),
                    token: request.get("token")
                })
            });
            history.replaceState(null, "", "/?job=" + encodeURIComponent(data.id));
            await poll(data.id);
        } catch (error) {
            showError(error);
        }
    } else if (existing) {
        showJob();
        await poll(existing);
    }
}

start();
