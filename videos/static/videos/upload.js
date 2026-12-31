import { api, follow, stageText } from "./common.js";

const form = document.querySelector("#upload");

document.querySelector("#guest")?.addEventListener("click", async () => {
  try {
    await api("/api/guest/", { method: "POST" });
    location.reload();
  } catch (error) {
    document.querySelector("#status").textContent = error.message;
  }
});

// The file goes straight to storage, not through our server.
// XMLHttpRequest is used because fetch cannot report upload progress.
function put(url, file, onProgress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", url);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => onProgress((event.loaded / event.total) * 100);
    request.onload = () => (request.status < 300 ? resolve() : reject(new Error("The upload was refused.")));
    request.onerror = () => reject(new Error("The upload failed. Check your connection."));
    request.send(file);
  });
}

if (form) {
  const job = document.querySelector("#job");
  const stage = document.querySelector("#stage");
  const bar = document.querySelector("#bar");
  const fileInput = form.elements.file;

  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    if (!file) return;
    document.querySelector("#chosen").textContent = `${file.name} · ${(file.size / 1048576).toFixed(1)} MB`;
    form.elements.title.value ||= file.name.replace(/\.[^.]+$/, "").slice(0, 120);
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = fileInput.files[0];
    const show = (text, percent) => {
      stage.textContent = text;
      bar.value = percent;
    };
    job.hidden = false;
    if (file.size > Number(form.dataset.maxMb) * 1048576) {
      show(`That file is larger than ${form.dataset.maxMb} MB.`, 0);
      return;
    }
    const button = form.querySelector("button");
    button.disabled = true;
    let unfinished; // an entry whose file has not arrived yet
    try {
      const { video, upload_url } = await api("/api/videos/", {
        method: "POST",
        body: {
          title: form.elements.title.value,
          visibility: form.elements.visibility.value,
          filename: file.name,
          size: file.size,
        },
      });
      unfinished = video.id;
      await put(upload_url, file, (percent) => show(`Uploading · ${Math.round(percent)}%`, percent));
      const queued = await api(`/api/videos/${video.id}/uploaded/`, { method: "POST" });
      unfinished = null;
      form.hidden = true;
      document.querySelector("#link").href = `/w/${video.id}/`;
      document.querySelector("#done").hidden = false;
      show(stageText(queued), 0);
      await follow(video.id, (now) => show(stageText(now), now.status === "done" ? 100 : now.progress));
    } catch (error) {
      show(error.message, 0);
      // Do not leave an empty entry using up one of the user's places.
      if (unfinished) await api(`/api/videos/${unfinished}/`, { method: "DELETE" }).catch(() => {});
      button.disabled = false;
    }
  });
}
