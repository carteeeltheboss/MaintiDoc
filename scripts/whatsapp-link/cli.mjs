import { appendFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { openSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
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

async function status(state, message) {
  await writeFile(statusPath, JSON.stringify({ state, pid: process.pid, message }) + "\n");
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

async function ask(question, previous, image) {
  const response = await fetch(base + "/api/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ file: pdf, question, previous, image, answer: Boolean(question) }),
    signal: AbortSignal.timeout(150_000),
  });
  if (!response.ok) throw new Error("MaintiDoc could not answer.");
  const result = await response.json();
  const cited = result.evidence.filter(item => result.citations.includes(item.id));
  const matches = result.evidence.filter(item => item.image_cosine != null).slice(0, 3);
  const sources = cited.length ? cited : matches;
  const pages = [...new Set(sources.map(item => item.page))].sort((a, b) => a - b);
  const text = result.response || (image && matches.length
    ? "Images similaires · " + matches.map(item => `p. ${item.page} (${item.image_cosine.toFixed(3)})`).join(", ")
    : "Aucune réponse vérifiée dans le PDF.");
  return pages.length ? `${text.slice(0, 3000)}\n\nSource · ${pdf.split("/").at(-1)} · p. ${pages.join(", ")}` : text;
}

async function run() {
  await mkdir(data, { recursive: true });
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
  let previous = "";
  let queue = Promise.resolve();
  let attempts = 0;
  let selfTest = process.argv.includes("--self-test");

  async function handle(socket, incoming) {
    const { key } = incoming;
    if (!key?.id || seen.has(key.id)) return;
    const content = normalizeMessageContent(incoming.message);
    const media = content?.imageMessage;
    const caption = (media?.caption ?? content?.conversation ?? content?.extendedTextMessage?.text ?? "").trim();
    if (caption.startsWith(replyPrefix)) return;
    const command = /^\/md\s+\S/i.test(caption);
    const question = caption.replace(/^\/md(?:\s+|$)/i, "").trim();
    if ((!media && !command && !question.endsWith("?")) || question.length > 2000) return;
    if (media && !["image/jpeg", "image/png"].includes(media.mimetype)) return;

    const own = [socket.user?.id, socket.user?.lid, state.creds.me?.id, state.creds.me?.lid]
      .filter(Boolean).map(jidNormalizedUser);
    const chat = jidNormalizedUser(key.remoteJid || "");
    if (!/@(s\.whatsapp\.net|lid)$/.test(chat)) return;
    if (!own.includes(chat)) {
      if (!key.fromMe) return;
      const mappings = socket.signalRepository.lidMapping;
      const mapped = chat.endsWith("@lid") ? await mappings.getPNForLID(chat) : await mappings.getLIDForPN(chat);
      if (!mapped || !own.includes(jidNormalizedUser(mapped))) return;
    }
    seen.add(key.id);
    await appendFile(seenPath, key.id + "\n", "utf8");
    await status("connected", "received");
    console.log("Question received. Searching your PDF...");
    try {
      let image;
      if (media) {
        if (Number(media.fileLength) > maxImage) throw new Error("Image exceeds 8 MiB.");
        const bytes = await downloadMediaMessage({ ...incoming, message: content }, "buffer", {});
        if (bytes.length > maxImage) throw new Error("Image exceeds 8 MiB.");
        image = bytes.toString("base64");
      }
      const answer = await ask(question, previous, image);
      if (question) previous = question;
      await socket.sendMessage(chat, { text: `${replyPrefix}\n${answer}` });
      await status("connected", "answered");
      console.log("MaintiDoc replied in Message Yourself.");
    } catch {
      await status("connected", "failed");
      console.log("MaintiDoc could not process that message.");
    }
  }

  function connect() {
    const socket = makeWASocket({ auth: state, logger, markOnlineOnConnect: false, syncFullHistory: false, emitOwnEvents: true,
      shouldSyncHistoryMessage: () => false });
    socket.ev.on("creds.update", saveCreds);
    socket.ev.on("messages.upsert", ({ type, messages }) => {
      for (const message of messages) {
        if (type !== "notify" && !(type === "append" && Number(message.messageTimestamp) * 1000 >= Date.now() - 300_000)) {
          continue;
        }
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
        console.log("Connected. In Message Yourself, send: /md Que signifie le code AL-03 ?");
        await status("connected");
        if (selfTest) {
          selfTest = false;
          const self = jidNormalizedUser(socket.user?.lid || socket.user?.id || "");
          if (self) {
            try {
              await socket.sendMessage(self, { text: "/md Que signifie le code AL-03 ?" });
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

run().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
