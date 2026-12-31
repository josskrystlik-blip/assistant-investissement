"use strict";

const message = document.getElementById("message");

function show(text) {
  message.textContent = text;
  message.hidden = false;
  message.scrollIntoView({ block: "center" });
}

async function post(path, body = {}) {
  const answer = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const content = await answer.json().catch(() => ({}));
  if (!answer.ok) throw new Error(content.error || "la console ne répond pas correctement");
  return content;
}

const toBytes = (text) =>
  Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const toText = (buffer) =>
  btoa(String.fromCharCode(...new Uint8Array(buffer)))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const withBytes = (items = []) => items.map((item) => ({ ...item, id: toBytes(item.id) }));

function encode(credential, names) {
  const response = {};
  for (const name of names) {
    if (credential.response[name]) response[name] = toText(credential.response[name]);
  }
  return JSON.stringify({
    id: credential.id,
    rawId: toText(credential.rawId),
    type: credential.type,
    response,
  });
}

async function sign(started) {
  const options = JSON.parse(started.options);
  options.challenge = toBytes(options.challenge);
  options.allowCredentials = withBytes(options.allowCredentials);
  const credential = await navigator.credentials.get({ publicKey: options });
  const names = ["clientDataJSON", "authenticatorData", "signature", "userHandle"];
  return { challenge: started.challenge, response: encode(credential, names) };
}

async function create(started) {
  const options = JSON.parse(started.options);
  options.challenge = toBytes(options.challenge);
  options.user.id = toBytes(options.user.id);
  options.excludeCredentials = withBytes(options.excludeCredentials);
  const credential = await navigator.credentials.create({ publicKey: options });
  const names = ["clientDataJSON", "attestationObject"];
  return { challenge: started.challenge, response: encode(credential, names) };
}

async function login() {
  return post("/api/login", await sign(await post("/api/login/start")));
}

async function enroll(form) {
  const { code, label } = Object.fromEntries(new FormData(form));
  const existing = await post("/api/keys/authorise/start", { code });
  if (existing.challenge) await post("/api/keys/authorise", await sign(existing));
  const created = await create(await post("/api/keys/start", { code }));
  return post("/api/keys", { ...created, code, label });
}

async function signAction({ sign: purpose, target, seen }) {
  const started = await post("/api/signatures/start", { purpose, target, seen });
  return post(`/api/signatures/${purpose}`, await sign(started));
}

async function run(action) {
  const buttons = document.querySelectorAll("button");
  buttons.forEach((button) => { button.disabled = true; });
  message.hidden = true;
  try {
    const { next } = await action();
    if (next) location.assign(next);
    else location.reload();
  } catch (error) {
    const isDevice = error instanceof DOMException;
    show(isDevice ? "Clé d'accès non utilisée : rien n'a été signé." : `Refusé : ${error.message}`);
    buttons.forEach((button) => { button.disabled = false; });
  }
}

for (const button of document.querySelectorAll("button[data-login]")) {
  button.addEventListener("click", () => run(login));
}
for (const button of document.querySelectorAll("button[data-sign]")) {
  button.addEventListener("click", () => run(() => signAction(button.dataset)));
}
for (const button of document.querySelectorAll("button[data-post]")) {
  button.addEventListener("click", () => run(() => post(button.dataset.post)));
}
for (const form of document.querySelectorAll("form")) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    run(() => {
      if ("enroll" in form.dataset) return enroll(form);
      const data = new FormData(form);
      const body = Object.fromEntries(data);
      if (data.has("references")) body.references = data.getAll("references");
      if (body.executed_at) body.executed_at = new Date(body.executed_at).toISOString();
      if (form.dataset.id) body.id = form.dataset.id;
      return post(form.dataset.post, body);
    });
  });
}
for (const time of document.querySelectorAll("time")) {
  const format = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });
  time.textContent = format.format(new Date(time.dateTime));
}
