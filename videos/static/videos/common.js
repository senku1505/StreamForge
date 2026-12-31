// Shared helpers. Elements are built with el() and never from HTML strings,
// so a title or username can only ever be shown as text.

function csrfToken() {
  return document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] ?? "";
}

function errorText(data) {
  if (!data) return "";
  return data.error ?? data.detail ?? Object.values(data).flat().join(" ");
}

export async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRFToken"] = csrfToken();
  const response = await fetch(path, { method, headers, body: body && JSON.stringify(body) });
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new Error(errorText(data) || `Request failed (${response.status})`);
  return data;
}

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.filter(Boolean));
  return node;
}

export function clock(seconds) {
  const s = Math.round(seconds ?? 0);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

const STAGES = {
  starting: "Starting", downloading: "Fetching your file", analyzing: "Reading the video",
  transcoding: "Encoding", thumbnails: "Making previews", captions: "Writing captions",
  uploading: "Publishing", improving: "Encoding higher qualities",
};

export function stageText(video) {
  if (video.playable && (video.status === "queued" || video.status === "processing")) {
    return `Ready to watch. Adding higher qualities · ${video.progress}%`;
  }
  if (video.status === "queued") return "Waiting for the worker. A sleeping worker can take a minute.";
  if (video.status === "processing") return `${STAGES[video.stage] ?? "Processing"} · ${video.progress}%`;
  if (video.status === "uploading") return "Upload not finished";
  if (video.status === "failed") return video.error || "Failed";
  return "Ready";
}

// Ask how a job is going until it ends.
export async function follow(id, onUpdate) {
  for (let misses = 0; misses < 5; ) {
    await new Promise((resolve) => setTimeout(resolve, 2000));
    let video;
    try {
      video = await api(`/api/videos/${id}/`);
      misses = 0;
    } catch {
      misses += 1;
      continue;
    }
    onUpdate(video);
    if (video.status === "done" || video.status === "failed") return;
  }
}

// Thumbnail that flips through a 5x5 sheet of frames on hover.
export function thumbnail(video) {
  const frames = el("div", { class: "frames" });
  const box = el(
    "div",
    { class: "thumb" },
    video.thumbnail && el("img", { src: video.thumbnail, alt: "", loading: "lazy" }),
    frames,
    video.duration && el("span", { class: "time" }, clock(video.duration)),
  );
  let timer;
  box.addEventListener("mouseenter", () => {
    if (!video.sprite) return;
    frames.style.backgroundImage = `url("${video.sprite}")`;
    let i = 0;
    timer = setInterval(() => {
      frames.style.backgroundPosition = `${(i % 5) * 25}% ${Math.floor(i / 5) * 25}%`;
      frames.classList.add("on");
      i = (i + 1) % 25;
    }, 220);
  });
  box.addEventListener("mouseleave", () => {
    clearInterval(timer);
    frames.classList.remove("on");
  });
  return box;
}

document.querySelector("#logout")?.addEventListener("click", async () => {
  await api("/api/logout/", { method: "POST" });
  location.assign("/");
});
