import { api, el, follow, stageText } from "./common.js";
import { createPlayer } from "./player.js";

const watch = document.querySelector("#watch");
const { id, status } = watch.dataset;
const box = document.querySelector("#player");

document.querySelector("#share").addEventListener("click", async (event) => {
  await navigator.clipboard.writeText(location.href);
  event.target.textContent = "Link copied";
});

const player = box && createPlayer(box, `/v/${id}/master.m3u8`);
player?.addEventListener("play", () => api(`/api/videos/${id}/view/`, { method: "POST" }).catch(() => {}), {
  once: true,
});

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
