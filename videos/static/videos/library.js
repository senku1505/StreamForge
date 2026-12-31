import { api, el, thumbnail } from "./common.js";

const list = document.querySelector("#videos");
const status = document.querySelector("#status");
const more = document.querySelector("#more");
const input = document.querySelector("#search input");

let page = 1;
let latest = 0;
let timer;

function card(video) {
  return el(
    "li",
    {},
    el(
      "a",
      { href: `/w/${video.id}/` },
      thumbnail(video),
      el("h2", {}, video.title),
      el("p", { class: "meta" }, `${video.owner} · ${video.views} view${video.views === 1 ? "" : "s"}`),
    ),
  );
}

async function load(reset) {
  if (reset) page = 1;
  const request = ++latest;
  const q = input.value.trim();
  try {
    const data = await api(`/api/videos/?page=${page}&q=${encodeURIComponent(q)}`);
    if (request !== latest) return; // a newer search has started
    if (reset) list.replaceChildren();
    list.append(...data.videos.map(card));
    more.hidden = !data.more;
    status.textContent = list.children.length ? "" : q ? "Nothing matches." : "No public videos yet.";
  } catch (error) {
    status.textContent = error.message;
  }
}

input.value = new URLSearchParams(location.search).get("q") ?? "";
input.addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(() => {
    const q = input.value.trim();
    history.replaceState(null, "", q ? `?q=${encodeURIComponent(q)}` : "/");
    load(true);
  }, 250);
});
document.querySelector("#search").addEventListener("submit", (event) => event.preventDefault());
more.addEventListener("click", () => {
  page += 1;
  load(false);
});
load(true);
