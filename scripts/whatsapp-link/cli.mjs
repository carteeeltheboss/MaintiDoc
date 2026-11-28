import { appendFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { openSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import makeWASocket, {
  DisconnectReason, downloadMediaMessage, jidNormalizedUser, normalizeMessageContent, useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";
import qr from "qrcode-terminal";

const data = fileURLToPath(new URL("../../.local/whatsapp-link/", import.meta.url));
const base = "http://127.0.0.1:8765";
const pdf = "manuals/Manuel_Maintenance_SAN_Projet_Integrateur.pdf";
const maxImage = 8 * 1024 * 1024;
const logger = pino({ level: "silent" });
const seenPath = join(data, "seen");
const statusPath = join(data, "status.json");
const lockPath = join(data, "bridge.pid");
const replyPrefix = "[MaintiDoc]";
const testQuestions = [
  "1. Que signifie le code AL-03 et à qui faut-il remonter l’incident ?",
  "2. Que signifie le code AL-02 et quelles références faut-il consulter ?",
  "3. À quoi sert le multipathing (MPIO) dans ce SAN ?",
  "4. Une photo du voyant orange suffit-elle à identifier la cause ? Quelles informations faut-il demander ?",
];

async function status(state, message, details = {}) {
  await writeFile(statusPath, JSON.stringify({ state, pid: process.pid, message, ...details }) + "\n");
}

function lock() {
  let fd;
  try {
    fd = openSync(lockPath, "wx");
  } catch (error) {
    if (error.code !== "EEXIST") throw error;
    const pid = Number(readFileSync(lockPath, "utf8"));
    if (!Number.isInteger(pid) || pid < 1) throw new Error("A pairing terminal is starting.");
    try {
      process.kill(pid, 0);
      throw new Error("The MaintiDoc WhatsApp terminal is already open.");
    } catch (check) {
      if (check.code !== "ESRCH") throw check;
    }
    unlinkSync(lockPath);
    fd = openSync(lockPath, "wx");
  }
  writeFileSync(fd, String(process.pid));
  process.once("exit", () => {
    try { unlinkSync(lockPath); } catch {}
  });
  process.once("SIGINT", () => process.exit(0));
}

async function search(question, previous = "", image, answer = Boolean(question)) {
  const body = JSON.stringify({ file: pdf, question, previous, image, answer, general: answer });
  for (const wait of [0, 750, 1500, 3000]) {
    if (wait) await delay(wait);
    let response;
    try {
      response = await fetch(base + "/api/search", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body, signal: AbortSignal.timeout(150_000),
      });
    } catch (error) {
      if (error.cause?.code !== "ECONNREFUSED") throw error;
      continue;
    }
    if (response.ok) return response.json();
    if (![502, 503, 504].includes(response.status)) break;
    await response.body?.cancel();
  }
  throw new Error("MaintiDoc could not answer.");
}

export function imageReferences(result, question, image) {
  if (result.status === "general") return [];
  const references = result.reference_images ?? [];
  const visualRequest = /\b(?:fig(?:ure)?|photo(?:graphie)?s?|sch[eé]mas?|images?|illustrations?|diagram(?:me)?s?)\b/i.test(question);
  const citedPages = new Set(result.evidence.filter(item => result.citations.includes(item.id)).map(item => item.page));
  const figures = result.evidence.filter(item => item.image_url && (
    result.citations.includes(item.id) || (image && item.image_cosine != null) || visualRequest
  ));
  figures.sort((a, b) =>
    Number(citedPages.has(b.page)) - Number(citedPages.has(a.page)) ||
    (b.image_cosine ?? b.text_image_cosine ?? 0) - (a.image_cosine ?? a.text_image_cosine ?? 0)
  );
  const unique = new Map();
  for (const ref of [...references, ...figures]) {
    if (!unique.has(ref.id)) unique.set(ref.id, ref);
  }
  return [...unique.values()].slice(0, image ? 2 : Math.max(1, references.length));
}

async function sendReference(socket, chat, reference, title = reference.figure || "Illustration du PDF") {
  if (!/^\/image\/[0-9a-f-]{36}$/i.test(reference.image_url)) throw new Error("Invalid local image reference");
  const response = await fetch(base + reference.image_url, { signal: AbortSignal.timeout(15_000) });
  const mime = response.headers.get("content-type");
  if (!response.ok || !["image/png", "image/jpeg"].includes(mime)) throw new Error("Unsupported reference image");
  const image = Buffer.from(await response.arrayBuffer());
  if (!image.length || image.length > maxImage) throw new Error("Unsupported reference image size");
  const sent = await socket.sendMessage(chat, {
    image, mimetype: mime,
    caption: `${replyPrefix} ${title}\n${pdf.split("/").at(-1)} · p. ${reference.page}`,
  });
  if (!sent?.key?.id) throw new Error("Missing outgoing image ID");
}

export function formatReply(result, image) {
  if (result.status === "general" && result.response) {
    return `Réponse générale · sans citation du manuel\n\n${result.response}`;
  }
  const cited = result.evidence.filter(item => result.citations.includes(item.id));
  const matches = result.evidence.filter(item => item.image_cosine != null).slice(0, 3);
  const excerpts = result.evidence.filter(item => item.text).slice(0, 2);
  let sources, text;
  if (result.response && cited.length) {
    text = result.response;
    sources = cited;
  } else if (image && matches.length) {
    text = "Images similaires · " + matches.map(item => `p. ${item.page} (${item.image_cosine.toFixed(3)})`).join(", ");
    sources = matches;
  } else if (excerpts.length) {
    text = "Je n’ai pas pu formuler une réponse vérifiée. Voici les passages proposés par la recherche :\n\n" +
      excerpts.map(item => `p. ${item.page} · ${item.text.trim().slice(0, 440)}`).join("\n\n");
    sources = excerpts;
  } else if (result.retrieval_reason === "no_exact_identifier") {
    return "Je n’ai pas retrouvé le code demandé dans le PDF. Vérifiez le code et réessayez.";
  } else if (result.status === "unavailable" || result.status === "error") {
    return "Le moteur de réponse est indisponible pour le moment. Réessayez dans un instant.";
  } else {
    return "Je n’ai retrouvé aucun passage permettant de répondre. Précisez le code ou le sujet.";
  }
  const pages = [...new Set(sources.map(item => item.page))].sort((a, b) => a - b);
  return pages.length ? `${text.slice(0, 3000)}\n\nSource · ${pdf.split("/").at(-1)} · p. ${pages.join(", ")}` : text;
}

export async function routeDirectMessage(socket, me, incoming) {
  const { key } = incoming;
  const chat = jidNormalizedUser(key?.remoteJid || "");
  if (!key?.id || !/@(s\.whatsapp\.net|lid)$/.test(chat)) return;
  const own = [socket.user?.id, socket.user?.lid, me?.id, me?.lid].filter(Boolean).map(jidNormalizedUser);
  let self = own.includes(chat);
  if (key.fromMe && !self) {
    const mappings = socket.signalRepository.lidMapping;
    const mapped = chat.endsWith("@lid") ? await mappings.getPNForLID(chat) : await mappings.getLIDForPN(chat);
    self = Boolean(mapped && own.includes(jidNormalizedUser(mapped)));
    if (!self) return;
  }

  const content = normalizeMessageContent(incoming.message);
  const media = content?.imageMessage;
  const caption = (media?.caption ?? content?.conversation ?? content?.extendedTextMessage?.text ?? "").trim();
  if (caption.startsWith(replyPrefix)) return;
  const question = caption.replace(/^\/md(?:\s+|$)/i, "").trim();
  if ((!media && !question) || question.length > 2000) return;
  if (self && !media && !/^\/md\s+\S/i.test(caption) && !question.endsWith("?")) return;
  if (media && !["image/jpeg", "image/png"].includes(media.mimetype)) return;

  const alternate = jidNormalizedUser(key.remoteJidAlt || "");
  const contact = self ? own[0] : chat.endsWith("@lid") && alternate.endsWith("@s.whatsapp.net") &&
    !own.includes(alternate) ? alternate : chat;
  return { chat, contact, content, media, question, self };
}

async function run() {
  await mkdir(data, { recursive: true });
  const temporary = join(data, "tmp");
  await mkdir(temporary, { recursive: true });
  process.env.TEMP = process.env.TMP = temporary;
  lock();
  await status("starting");
  const library = await fetch(base + "/api/library", { signal: AbortSignal.timeout(5000) });
  if (!library.ok || !(await library.json()).files.some(file => file.file === pdf && file.pages)) {
    throw new Error("Start MaintiDoc on port 8765 with the indexed PDF before pairing.");
  }
  const { state, saveCreds } = await useMultiFileAuthState(join(data, "auth"));
  const seen = new Set((await readFile(seenPath, "utf8").catch(error => {
    if (error.code !== "ENOENT") throw error;
    return "";
  })).split("\n"));
  const conversations = new Map();
  const started = Math.floor(Date.now() / 1000);
  let queue = Promise.resolve();
  let attempts = 0;
  let selfTest = process.argv.includes("--self-test");
  let sendQuestions = process.argv.includes("--send-test-questions");
  let sendImages = process.argv.includes("--send-test-images");

  async function handle(socket, incoming) {
    const { key } = incoming;
    if (!key?.id || seen.has(key.id)) return;
    const request = await routeDirectMessage(socket, state.creds.me, incoming);
    if (!request) return;
    const { chat, contact, content, media, question, self } = request;
    seen.add(key.id);
    await appendFile(seenPath, key.id + "\n", "utf8");
    await status("connected", "received");
    console.log("Question received. Searching your PDF...");
    let sending = false;
    try {
      let image;
      if (media) {
        if (Number(media.fileLength) > maxImage) throw new Error("Image exceeds 8 MiB.");
        const bytes = await downloadMediaMessage({ ...incoming, message: content }, "buffer", {});
        if (bytes.length > maxImage) throw new Error("Image exceeds 8 MiB.");
        image = bytes.toString("base64");
      }
      const previous = conversations.get(contact);
      const context = previous && Date.now() - previous.at < 86_400_000 ? previous.question : "";
      const result = await search(question, context, image);
      const answer = formatReply(result, image);
      sending = true;
      await socket.sendMessage(chat, { text: `${replyPrefix}\n${answer}` });
      const references = imageReferences(result, question, image);
      let attachments = 0;
      for (const reference of references) {
        try {
          await sendReference(socket, chat, reference);
          attachments++;
        }
        catch { console.log("Could not attach a reference image."); }
      }
      if (question) {
        conversations.delete(contact);
        conversations.set(contact, { question, at: Date.now() });
        if (conversations.size > 256) conversations.delete(conversations.keys().next().value);
      }
      await status("connected", "answered", { chat: self ? "self" : "private", attachments,
        references: references.length, answerType: result.status });
      console.log("MaintiDoc replied in the originating private chat.");
    } catch {
      await status("connected", "failed");
      console.log("MaintiDoc could not process that message.");
      if (!sending) {
        try {
          await socket.sendMessage(chat, { text: `${replyPrefix}\nLe traitement a échoué. Réessayez dans un instant.` });
        } catch {}
      }
    }
  }

  function connect() {
    const socket = makeWASocket({ auth: state, logger, markOnlineOnConnect: false, syncFullHistory: false, emitOwnEvents: true,
      shouldSyncHistoryMessage: () => false });
    socket.ev.on("creds.update", saveCreds);
    socket.ev.on("messages.upsert", ({ type, messages }) => {
      for (const message of messages) {
        const timestamp = Number(message.messageTimestamp);
        if ((timestamp && timestamp < started) || (type !== "notify" && !(type === "append" && timestamp >= started))) continue;
        queue = queue.then(() => handle(socket, message)).catch(() => console.log("Message processing failed."));
      }
    });
    socket.ev.on("connection.update", async ({ connection, qr: code, lastDisconnect }) => {
      if (code) {
        console.log("\nWhatsApp > Linked devices > Link a device. Scan this QR code:\n");
        qr.generate(code, { small: true });
        await status("qr_ready");
      }
      if (connection === "open") {
        attempts = 0;
        console.log("Connected. Anyone can send a private message to this number and ask about the manual.");
        await status("connected");
        if (selfTest || sendQuestions || sendImages) {
          const questions = sendQuestions;
          const images = sendImages;
          selfTest = false;
          sendQuestions = false;
          sendImages = false;
          const self = jidNormalizedUser(socket.user?.lid || socket.user?.id || "");
          if (self) {
            try {
              if (images) {
                for (const [question, page, title] of [
                  ["FIG-02 chemins Fibre Channel", 3, "FIG-02 · Chemins Fibre Channel"],
                  ["FIG-04 voyant orange", 5, "FIG-04 · Voyants du SAN"],
                ]) {
                  const result = await search(question, "", undefined, false);
                  const reference = result.evidence.find(item => item.image_url && item.page === page);
                  if (!reference) throw new Error("Reference missing from search");
                  await sendReference(socket, self, reference, title);
                }
                await status("connected", "test_images_sent");
                console.log("Two reference images sent to Message Yourself.");
                return;
              }
              const text = questions
                ? `${replyPrefix} Questions de test du PDF SAN\n\n${testQuestions.join("\n\n")}`
                : "/md Que signifie le code AL-03 ?";
              const sent = await socket.sendMessage(self, { text });
              if (questions) {
                if (!sent?.key?.id) throw new Error("Missing outgoing message ID");
                await status("connected", "test_questions_sent");
                console.log("Four test questions sent to Message Yourself.");
              }
            } catch {
              await status("connected", "test_send_failed");
            }
          }
        }
      }
      if (connection !== "close") return;
      const reason = lastDisconnect?.error?.output?.statusCode;
      if ([DisconnectReason.loggedOut, DisconnectReason.connectionReplaced].includes(reason) || ++attempts > 5) {
        await status("disconnected");
        console.error(`WhatsApp disconnected (${reason ?? "unknown"}).`);
        process.exit(1);
      }
      setTimeout(connect, reason === DisconnectReason.restartRequired ? 300 : 2000);
    });
  }

  connect();
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  run().catch(error => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
