import { api } from "./common.js";

const form = document.querySelector("#account");
const status = document.querySelector("#status");
let creating = false;

function destination() {
  const next = new URLSearchParams(location.search).get("next") ?? "/studio/";
  // Only ever redirect within this site.
  const url = new URL(next, location.origin);
  return url.origin === location.origin ? url.pathname + url.search : "/studio/";
}

async function send(path, body) {
  status.textContent = "";
  try {
    await api(path, { method: "POST", body });
    location.assign(destination());
  } catch (error) {
    status.textContent = error.message;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  send(creating ? "/api/signup/" : "/api/login/", {
    username: form.elements.username.value,
    password: form.elements.password.value,
  });
});

document.querySelector("#switch").addEventListener("click", (event) => {
  creating = !creating;
  document.querySelector("#heading").textContent = creating ? "Create an account" : "Sign in";
  document.querySelector("#submit").textContent = creating ? "Create account" : "Sign in";
  event.target.textContent = creating ? "I have an account" : "Create an account";
  form.elements.password.autocomplete = creating ? "new-password" : "current-password";
  status.textContent = "";
});

document.querySelector("#guest").addEventListener("click", () => send("/api/guest/"));
