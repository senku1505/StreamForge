/* global Hls */
// The video player: hls.js for adaptive streaming, plus our own controls.
import { clock, el } from "./common.js";

const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];

export function createPlayer(box, source) {
  const $ = (selector) => box.querySelector(selector);
  const video = $("video");
  const timeline = $(".timeline");
  const volume = $(".volume");
  const flash = $(".flash");
  let hls = null;
  let idle;
  let flashTimer;

  // Show a short note in the middle of the picture ("+5 s", "1.5×").
  function say(text) {
    flash.textContent = text;
    flash.classList.add("on");
    clearTimeout(flashTimer);
    flashTimer = setTimeout(() => flash.classList.remove("on"), 800);
  }

  // Controls hide while playing, and come back when you move or press a key.
  function wake() {
    box.classList.remove("idle");
    clearTimeout(idle);
    idle = setTimeout(() => {
      const menuOpen = box.querySelector(".list:not([hidden])");
      if (!video.paused && !menuOpen) box.classList.add("idle");
    }, 2500);
  }

  const toggle = () => (video.paused ? video.play().catch(() => {}) : video.pause());

  function seekTo(seconds) {
    video.currentTime = Math.min(Math.max(seconds, 0), video.duration || 0);
  }

  function seekBy(seconds) {
    seekTo(video.currentTime + seconds);
    say(`${seconds > 0 ? "+" : "−"}${Math.abs(seconds)} s`);
  }

  function setVolume(value) {
    video.volume = Math.min(Math.max(value, 0), 1);
    video.muted = video.volume === 0;
  }

  // A drop-up list of choices, used for speed and quality.
  function menu(root, choices, onPick) {
    const button = root.querySelector("button");
    const list = root.querySelector(".list");
    const close = () => {
      list.hidden = true;
      button.setAttribute("aria-expanded", "false");
    };
    list.replaceChildren(
      ...choices.map(([label, value]) => {
        const item = el("button", { type: "button", "data-value": String(value) }, label);
        item.addEventListener("click", () => {
          onPick(value);
          close();
        });
        return item;
      }),
    );
    button.onclick = () => {
      const open = list.hidden;
      for (const other of box.querySelectorAll(".list")) other.hidden = true;
      list.hidden = !open;
      button.setAttribute("aria-expanded", String(open));
    };
    return {
      close,
      show(value, label) {
        button.textContent = label;
        for (const item of list.children) {
          item.setAttribute("aria-pressed", String(item.dataset.value === String(value)));
        }
      },
    };
  }

  function setSpeed(value) {
    video.playbackRate = value;
    say(`${value}×`);
  }
  const speed = menu($(".speed"), SPEEDS.map((s) => [`${s}×`, s]), setSpeed);
  function stepSpeed(step) {
    const index = SPEEDS.indexOf(video.playbackRate) + step;
    if (SPEEDS[index]) setSpeed(SPEEDS[index]);
  }

  function qualityMenu() {
    const name = (level) => `${Math.min(level.width, level.height)}p`;
    const choices = hls.levels.map((level, index) => [name(level), index]).reverse();
    let chosen = -1; // -1 means automatic
    const quality = menu($(".quality"), [["Auto", -1], ...choices], (value) => {
      chosen = value;
      hls.nextLevel = value; // from the next 6-second segment, keeping what is already loaded
      label();
      say(value === -1 ? "Quality: auto" : `Quality: ${name(hls.levels[value])}`);
    });
    const label = () => {
      const playing = hls.levels[hls.currentLevel];
      const text = chosen === -1 ? (playing ? `Auto · ${name(playing)}` : "Auto") : name(hls.levels[chosen]);
      quality.show(chosen, text);
    };
    hls.on(Hls.Events.LEVEL_SWITCHED, label);
    label();
  }

  // A still of the current frame, saved as a PNG at the quality now playing.
  function screenshot() {
    if (!video.videoWidth) return;
    const canvas = el("canvas", { width: video.videoWidth, height: video.videoHeight });
    canvas.getContext("2d").drawImage(video, 0, 0);
    canvas.toBlob((blob) => {
      if (!blob) return say("Could not save the frame");
      const name = document.title.split(" · ")[0].replace(/[^\p{L}\p{N}]+/gu, "-");
      const link = el("a", { href: URL.createObjectURL(blob), download: `${name}-${clock(video.currentTime).replace(":", ".")}.png` });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      say("Screenshot saved");
    }, "image/png");
  }

  function fullscreen() {
    if (document.fullscreenElement) return document.exitFullscreen();
    if (box.requestFullscreen) return box.requestFullscreen();
    video.webkitEnterFullscreen?.(); // iPhone only lets the video itself go full screen
  }

  // --- Keep the controls in step with the video ---
  function progress() {
    const length = video.duration || 0;
    const played = length ? video.currentTime / length : 0;
    const ranges = video.buffered;
    const loaded = length && ranges.length ? ranges.end(ranges.length - 1) / length : 0;
    timeline.value = String(Math.round(played * 1000));
    timeline.style.setProperty("--played", `${played * 100}%`);
    timeline.style.setProperty("--loaded", `${loaded * 100}%`);
    timeline.setAttribute("aria-valuetext", clock(video.currentTime));
    $(".clock").textContent = `${clock(video.currentTime)} / ${clock(length)}`;
  }

  function playState() {
    box.classList.toggle("playing", !video.paused);
    $(".play").setAttribute("aria-label", video.paused ? "Play" : "Pause");
    wake();
  }

  function volumeState() {
    const quiet = video.muted || video.volume === 0;
    box.classList.toggle("muted", quiet);
    volume.value = String(quiet ? 0 : video.volume);
    volume.style.setProperty("--played", `${volume.value * 100}%`);
    $(".mute").setAttribute("aria-label", quiet ? "Unmute" : "Mute");
    localStorage.setItem("volume", String(video.volume));
  }

  function speedState() {
    speed.show(video.playbackRate, `${video.playbackRate}×`);
  }

  for (const name of ["timeupdate", "durationchange", "progress"]) video.addEventListener(name, progress);
  for (const name of ["play", "pause", "ended"]) video.addEventListener(name, playState);
  video.addEventListener("volumechange", volumeState);
  video.addEventListener("ratechange", speedState);

  // --- Mouse and touch ---
  box.addEventListener("pointermove", wake);
  box.addEventListener("click", (event) => {
    if (!event.target.closest(".menu")) for (const list of box.querySelectorAll(".list")) list.hidden = true;
    const button = event.target.closest("button");
    if (button && event.detail > 0) button.blur(); // so Space keeps meaning play/pause
  });
  video.addEventListener("pointerup", (event) => {
    if (event.pointerType === "touch" && box.classList.contains("idle")) return wake();
    toggle();
  });
  video.addEventListener("dblclick", fullscreen);
  $(".big").addEventListener("click", toggle);
  $(".play").addEventListener("click", toggle);
  $(".mute").addEventListener("click", () => {
    video.muted = !(video.muted || video.volume === 0);
    if (!video.muted && video.volume === 0) setVolume(0.5);
  });
  volume.addEventListener("input", () => setVolume(Number(volume.value)));
  timeline.addEventListener("input", () => seekTo((timeline.value / 1000) * video.duration));
  $(".shot").addEventListener("click", screenshot);
  $(".full").addEventListener("click", fullscreen);
  if (document.pictureInPictureEnabled) {
    $(".pip").addEventListener("click", () =>
      (document.pictureInPictureElement ? document.exitPictureInPicture() : video.requestPictureInPicture()).catch(() => {}),
    );
  } else {
    $(".pip").hidden = true;
  }

  // Hovering the timeline shows the frame at that moment, cut from the 5x5 sheet.
  const preview = $(".preview");
  if (box.dataset.sprite) preview.querySelector(".frame").style.backgroundImage = `url("${box.dataset.sprite}")`;
  timeline.addEventListener("pointermove", (event) => {
    if (!video.duration) return;
    const rect = timeline.getBoundingClientRect();
    const at = Math.min(Math.max((event.clientX - rect.left) / rect.width, 0), 1);
    const index = Math.min(Math.floor(at * 25), 24);
    preview.querySelector(".frame").style.backgroundPosition = `${(index % 5) * 25}% ${Math.floor(index / 5) * 25}%`;
    preview.querySelector("span").textContent = clock(at * video.duration);
    preview.hidden = false;
    preview.style.left = `${Math.min(Math.max(at * rect.width, 80), rect.width - 80)}px`;
  });
  timeline.addEventListener("pointerleave", () => (preview.hidden = true));

  // --- Keyboard ---
  document.addEventListener("keydown", (event) => {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const target = event.target;
    // Leave form fields alone, and let Space press whatever button has keyboard focus.
    if (target.closest("input:not([type=range]), textarea, select, [contenteditable]")) return;
    if ((event.key === " " || event.key === "Enter") && target.closest("button, a, summary")) return;
    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    const actions = {
      " ": toggle,
      k: toggle,
      ArrowLeft: () => seekBy(-5),
      ArrowRight: () => seekBy(5),
      j: () => seekBy(-10),
      l: () => seekBy(10),
      ArrowUp: () => {
        setVolume((video.muted ? 0 : video.volume) + 0.1);
        say(`Volume ${Math.round(video.volume * 100)}%`);
      },
      ArrowDown: () => {
        setVolume(video.volume - 0.1);
        say(`Volume ${Math.round(video.volume * 100)}%`);
      },
      m: () => $(".mute").click(),
      f: fullscreen,
      s: screenshot,
      "<": () => stepSpeed(-1),
      ">": () => stepSpeed(1),
      Escape: () => box.querySelectorAll(".list").forEach((list) => (list.hidden = true)),
    };
    const action = actions[key] ?? (/^[0-9]$/.test(key) ? () => seekTo((video.duration * key) / 10) : null);
    if (!action) return;
    event.preventDefault(); // no page scrolling
    wake();
    action();
  });

  // --- Load the stream ---
  if (window.Hls?.isSupported()) {
    hls = new Hls(); // picks the quality by itself, from how fast segments arrive
    hls.once(Hls.Events.MANIFEST_PARSED, qualityMenu);
    hls.loadSource(source);
    hls.attachMedia(video);
  } else {
    video.crossOrigin = "anonymous"; // so screenshots are allowed
    video.src = source; // plays HLS by itself, and picks the quality itself
    $(".quality").hidden = true;
  }

  const saved = Number(localStorage.getItem("volume") ?? 1);
  video.volume = Number.isFinite(saved) ? Math.min(Math.max(saved, 0), 1) : 1;
  speedState();
  volumeState();
  progress();
  return video;
}
