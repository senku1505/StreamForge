import { api, el, follow, stageText, thumbnail } from "./common.js";

const list = document.querySelector("#videos");
const status = document.querySelector("#status");
const more = document.querySelector("#more");
const guest = document.querySelector("#videos").dataset.guest === "1";
let page = 1;

const busy = (video) => video.status === "queued" || video.status === "processing";

function emptyNote() {
  status.textContent = list.children.length ? "" : "Nothing here yet. Upload your first video.";
}

function row(video) {
  const title = el("input", { type: "text", value: video.title, maxLength: 120, "aria-label": "Title" });
  const visibility = el(
    "select",
    { "aria-label": "Who can watch" },
    ...["unlisted", "private", "public"].map((value) =>
      el("option", { value, disabled: value === "public" && guest }, value[0].toUpperCase() + value.slice(1)),
    ),
  );
  visibility.value = video.visibility;
  const state = el("p", { class: "meta", "aria-live": "polite" });
  const bar = el("progress", { max: 100 });
  const picture = el("a", { href: `/w/${video.id}/` }, thumbnail(video));
  const retry = el("button", { type: "button" }, "Retry");
  let hasPicture = video.playable;
  const item = el(
    "li",
    {},
    picture,
    el(
      "div",
      {},
      title,
      state,
      bar,
      el(
        "div",
        { class: "actions" },
        visibility,
        el("a", { href: `/w/${video.id}/` }, "Open"),
        el("button", { type: "button", onclick: copy }, "Copy link"),
        retry,
        el("button", { type: "button", class: "danger", onclick: remove }, "Delete"),
      ),
    ),
  );

  function show(now) {
    const views = `${now.views} view${now.views === 1 ? "" : "s"}`;
    state.textContent = now.status === "done" ? views : stageText(now);
    state.classList.toggle("error", now.status === "failed");
    bar.hidden = !busy(now);
    bar.value = now.progress;
    retry.hidden = !now.can_retry;
    if (now.playable && !hasPicture) {
      picture.replaceChildren(thumbnail(now));
      hasPicture = true;
    }
  }

  async function save(changes) {
    try {
      video = await api(`/api/videos/${video.id}/`, { method: "PATCH", body: changes });
      state.textContent = "Saved";
    } catch (error) {
      state.textContent = error.message;
      title.value = video.title;
      visibility.value = video.visibility;
    }
  }

  async function copy() {
    await navigator.clipboard.writeText(`${location.origin}/w/${video.id}/`);
    state.textContent = video.visibility === "private" ? "Copied. Only you can open it." : "Link copied";
  }

  async function remove() {
    if (!confirm(`Delete “${video.title}”? This cannot be undone.`)) return;
    await api(`/api/videos/${video.id}/`, { method: "DELETE" });
    item.remove();
    emptyNote();
  }

  title.addEventListener("change", () => title.value.trim() && save({ title: title.value }));
  visibility.addEventListener("change", () => save({ visibility: visibility.value }));
  retry.addEventListener("click", async () => {
    show(await api(`/api/videos/${video.id}/retry/`, { method: "POST" }));
    follow(video.id, show);
  });

  show(video);
  if (busy(video)) follow(video.id, show);
  return item;
}

async function load() {
  try {
    const data = await api(`/api/videos/mine/?page=${page}`);
    list.append(...data.videos.map(row));
    more.hidden = !data.more;
    emptyNote();
  } catch (error) {
    status.textContent = error.message;
  }
}

more.addEventListener("click", () => {
  page += 1;
  load();
});
load();
