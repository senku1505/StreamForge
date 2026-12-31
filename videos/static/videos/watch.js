/* global Hls */
import { api, el, follow, stageText } from "./common.js";

const watch = document.querySelector("#watch");
const { id, status } = watch.dataset;
const player = watch.querySelector("video");

document.querySelector("#share").addEventListener("click", async (event) => {
  await navigator.clipboard.writeText(location.href);
  event.target.textContent = "Link copied";
});

function qualityButtons(hls) {
  const box = document.querySelector("#quality");
  const choose = (level, button) => {
    hls.currentLevel = level; // -1 means automatic
    for (const other of box.children) other.setAttribute("aria-pressed", other === button);
  };
  const button = (label, level) => {
    const node = el("button", { type: "button", "aria-pressed": level === -1 }, label);
    node.addEventListener("click", () => choose(level, node));
    return node;
  };
  const levels = hls.levels.map((level, index) => ({ index, height: Math.min(level.width, level.height) }));
  levels.sort((a, b) => b.height - a.height);
  box.replaceChildren(button("Auto", -1), ...levels.map((l) => button(`${l.height}p`, l.index)));
  box.hidden = hls.levels.length < 2;
}

if (player) {
  const source = `/v/${id}/master.m3u8`;
  if (window.Hls?.isSupported()) {
    const hls = new Hls();
    hls.on(Hls.Events.MANIFEST_PARSED, () => qualityButtons(hls));
    hls.loadSource(source);
    hls.attachMedia(player);
  } else {
    player.src = source; // Safari plays HLS by itself
  }
  player.addEventListener("play", () => api(`/api/videos/${id}/view/`, { method: "POST" }).catch(() => {}), {
    once: true,
  });
}

// Still being worked on: show progress, and pick up what is new when it arrives.
if (status === "queued" || status === "processing" || status === "uploading") {
  const stage = document.querySelector("#stage");
  const bar = document.querySelector("#bar");
  follow(id, (video) => {
    stage.textContent = stageText(video);
    bar.value = video.progress;
    const finished = video.status === "done" || video.status === "failed";
    if (!player) {
      if (video.playable || finished) location.reload();
    } else if (finished) {
      if (player.paused && player.currentTime === 0) location.reload();
      // Someone is watching: offer the reload instead of interrupting them.
      else stage.replaceChildren(el("a", { href: location.href }, "All qualities are ready. Reload"));
    }
  });
}
