import { Readable } from 'node:stream';
import { existsSync } from 'node:fs';
import {
  ChannelType, Client, Events, GatewayIntentBits, MessageFlags, Partials,
} from 'discord.js';
import {
  AudioPlayerStatus, EndBehaviorType, StreamType, VoiceConnectionStatus,
  createAudioPlayer, createAudioResource, entersState, joinVoiceChannel,
} from '@discordjs/voice';
import OpusScript from 'opusscript';

if (existsSync('.env')) process.loadEnvFile('.env');
const { DISCORD_TOKEN: token, DISCORD_USER_ID: owner, DISCORD_GUILD_ID: guildId,
  DISCORD_CHANNEL_ID: textChannel } = process.env;
if ((process.env.MAINTIDOC_MOCK_DISCORD !== '1' && !token) || !/^\d{17,20}$/.test(owner ?? '')) {
  console.error('Set DISCORD_TOKEN and DISCORD_USER_ID in .env.');
  process.exit(1);
}

const backend = process.env.MAINTIDOC_API_URL ?? 'http://127.0.0.1:8765';
const mediaBackend = process.env.MAINTIDOC_MEDIA_URL ?? 'http://127.0.0.1:8780';
const serviceToken = process.env.MAINTIDOC_DISCORD_API_TOKEN;
const defaultDocument = process.env.MAINTIDOC_DISCORD_DOCUMENT;
const previous = new Map();
if (!serviceToken || !defaultDocument) throw new Error('Set the MaintiDoc Discord service token and document.');
const client = new Client({
  intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildMessages, GatewayIntentBits.DirectMessages,
    GatewayIntentBits.MessageContent, GatewayIntentBits.GuildVoiceStates],
  partials: [Partials.Channel],
  allowedMentions: { parse: [], repliedUser: false },
});
const player = createAudioPlayer();
player.on('error', (error) => console.error('Playback:', error.message));
const voiceDebug = process.env.MAINTIDOC_DISCORD_VOICE_DEBUG === '1';

function normalizeSpokenAlarm(text) {
  const frenchDigits = ['zero', 'un', 'deux', 'trois', 'quatre', 'cinq', 'six', 'sept', 'huit', 'neuf'];
  const query = text
    .replace(/\bA[ .]*L[ .-]*z[eé]ro[ .-]+(z[eé]ro|un|deux|trois|quatre|cinq|six|sept|huit|neuf)\b/gi,
      (_, digit) => `AL-0${frenchDigits.indexOf(digit.toLowerCase().replace('é', 'e'))}`)
    .replace(/\bA[ .-]*L[ .-]*(\d)[ .-]+(\d)(?![\w-])/gi, (_, first, second) => `AL-${first}${second}`)
    .replace(/\bA[ .]*L[ .-]*(\d{1,2})\b/gi, (_, digits) => `AL-${digits.padStart(2, '0')}`);
  if (!/\bAL-\d{2}\b/.test(query)) return query;
  return query.replace(/\bsignie\b/gi, 'signifie')
    .replace(/^que signifie le code (AL-\d{2})[\s.!?]*$/i, 'Que signifie le code $1 ?');
}

function sendVoiceDebug(transcript, question, spoken, language, timing = '') {
  if (!voiceDebug) return;
  const lines = [
    'Voice debug',
    `STT language: ${language}`,
    `STT heard: ${transcript.slice(0, 500)}`,
    question !== transcript ? `RAG used: ${question.slice(0, 500)}` : '',
    `TTS said: ${spoken.slice(0, 700)}`,
    timing,
  ];
  void client.users.send(owner, lines.filter(Boolean).join('\n'))
    .catch((error) => console.error('Voice debug DM:', error.code ?? 'failed'));
}

player.on(AudioPlayerStatus.Playing, (_previous, state) => {
  const trace = state.resource.metadata;
  if (!trace) return;
  const playbackMs = Math.round(performance.now() - trace.lastFrameAt);
  console.log(JSON.stringify({ event: 'live-voice-playback', playbackMs, dave: trace.dave, language: trace.language }));
  sendVoiceDebug(trace.transcript, trace.question, trace.spoken, trace.language,
    `Last received audio to playback start: ${playbackMs} ms.`);
});
let voice;
let voiceTurn;
let queue = Promise.resolve();
let pending = 0;

async function api(route, body, audio = false) {
  const media = /^\/(transcribe|speak|frames)/.test(route);
  const response = await fetch((media ? mediaBackend : backend) + route, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': body instanceof Buffer ? 'application/octet-stream' : 'application/json',
      Authorization: `Bearer ${serviceToken}` },
    body: body === undefined || Buffer.isBuffer(body) ? body : JSON.stringify(body),
    signal: AbortSignal.timeout(170_000),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error || (typeof error.detail === 'string' ? error.detail : 'Local inference failed.'));
  }
  return audio ? Buffer.from(await response.arrayBuffer()) : response.json();
}

async function answer(text, image, key, spoken = false, language = 'en') {
  const command = /^!(history|tickets|prepare)\s+(\S+)(?:\s+([\s\S]+))?$/i.exec(text);
  if (command) {
    const [, operation, equipment, details = ''] = command;
    const action = operation.toLowerCase();
    const [title, description] = details.split('|', 2).map((part) => part.trim());
    const data = await api('/api/maintenance', { action, equipment_id: equipment.toUpperCase(), title, description });
    if (action === 'prepare') return { text: `Synthetic draft ${data.id} awaits explicit approval in MaintiDoc.` };
    const rows = action === 'history' ? [...data.events, ...data.incidents] : data.tickets;
    const records = rows.length ? rows.slice(0, 8).map((row) =>
      row.summary || row.payload?.title || row.title || String(row.id)).join('\n') : 'No records.';
    return { text: data.synthetic ? `Synthetic maintenance records\n${records}` : records };
  }
  const result = await api('/api/search', { file: defaultDocument, question: text,
    previous: previous.get(key) || '', image, answer: true, agent: true, general: true });
  if (text) {
    if (previous.size >= 32) previous.clear();
    previous.set(key, text.slice(0, 1000));
  }
  const cited = result.evidence.filter((item) => result.citations.includes(item.id));
  const pages = [...new Set(cited.map((item) => item.page))];
  const message = result.response || (result.status === 'unavailable'
    ? (language === 'fr' ? 'Le modèle est indisponible.' : 'The configured language model is unavailable.')
    : (language === 'fr' ? 'Je ne trouve pas de réponse vérifiable dans le manuel.' : 'I could not verify an answer from the manual.'));
  const sources = pages.length ? `\n\nSource: ${defaultDocument.split('/').at(-1)}, p. ${pages.join(', ')}` : '';
  const speech = pages.length ? message + ` Source, ${language === 'fr' ? 'pages du manuel' : 'manual pages'} ${pages.join(', ')}.` : message;
  return { text: spoken ? speech : message + sources, speech };
}

function enqueue(work) {
  if (pending >= 5) return Promise.reject(new Error('The assistant is busy. Try again shortly.'));
  pending++;
  const result = queue.then(work).finally(() => { pending--; });
  queue = result.catch(() => {});
  return result;
}

async function download(attachment, limit) {
  if (attachment.size > limit) throw new Error('That attachment exceeds the size limit.');
  const url = new URL(attachment.url);
  if (url.protocol !== 'https:' || !['cdn.discordapp.com', 'media.discordapp.net'].includes(url.hostname)) {
    throw new Error('Invalid Discord attachment URL.');
  }
  const response = await fetch(url, { redirect: 'error', signal: AbortSignal.timeout(25_000) });
  if (!response.ok) throw new Error('Could not download the attachment.');
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > limit) throw new Error('That attachment exceeds the size limit.');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks, size);
}

function leave() {
  const session = voice;
  voice = undefined;
  session?.stream?.destroy();
  player.stop(true);
  if (session && session.connection.state.status !== VoiceConnectionStatus.Destroyed) {
    session.connection.destroy();
  }
}

async function capture(session, userId) {
  if (userId !== owner || voice !== session || voiceTurn || player.state.status !== AudioPlayerStatus.Idle) return;
  voiceTurn = session;
  const frames = [];
  let bytes = 0;
  let lastFrameAt = performance.now();
  let decoder;
  let timer;
  try {
    const input = session.connection.receiver.subscribe(owner, {
      end: { behavior: EndBehaviorType.AfterSilence, duration: 850 },
    });
    session.stream = input;
    decoder = new OpusScript(48_000, 2, OpusScript.Application.VOIP);
    timer = setTimeout(() => input.destroy(), 15_000);
    try {
      for await (const packet of input) {
        lastFrameAt = performance.now();
        const pcm = Buffer.from(decoder.decode(packet));
        frames.push(pcm);
        bytes += pcm.length;
        if (bytes >= 15 * 48_000 * 4) break;
      }
    } catch (error) {
      if (!input.destroyed || error.code !== 'ERR_STREAM_PREMATURE_CLOSE') throw error;
    } finally {
      input.destroy();
      session.stream = undefined;
      clearTimeout(timer);
    }
    if (voice !== session || bytes < 48_000 * 4 * 0.35) return;
    await enqueue(async () => {
      if (voice !== session) return;
      const { text, language } = await api('/transcribe?pcm=true', Buffer.concat(frames));
      if (!text || voice !== session) return;
      const question = normalizeSpokenAlarm(text);
      const unclearAlarm = /\bAR?L-[A-Z]{2,}\b/i.test(question) && !/\bAL-\d{2}\b/i.test(question);
      const reply = unclearAlarm
        ? { text: language === 'fr'
          ? 'Pouvez-vous répéter le code d’alarme, lettre par lettre puis chiffre par chiffre ?'
          : 'Could you repeat the alarm code, one letter and digit at a time?' }
        : await answer(question, undefined, session.channelId, true, language);
      if (voice !== session) return;
      const spoken = reply.text.slice(0, 2000);
      const audio = await api('/speak', { text: spoken, language }, true);
      if (voice === session) {
        player.play(createAudioResource(Readable.from([audio]), {
          inputType: StreamType.OggOpus,
          metadata: { transcript: text, question, spoken, language, lastFrameAt, dave: Boolean(session.connection.voicePrivacyCode) },
        }));
      }
    });
  } catch (error) {
    console.error('Voice turn:', error.message);
  } finally {
    decoder?.delete();
    if (voiceTurn === session) voiceTurn = undefined;
  }
}

client.on(Events.VoiceStateUpdate, (_, state) => {
  if (!voice || state.guild.id !== voice.guildId) return;
  if ((state.id === owner && state.channelId !== voice.channelId) ||
      (state.channelId === voice.channelId && ![owner, client.user.id].includes(state.id))) leave();
});

client.once(Events.ClientReady, async () => {
  const commands = [
    { name: 'join', description: 'Join your voice channel' },
    { name: 'leave', description: 'Leave the voice channel' },
    { name: 'reset', description: 'Clear saved conversation history' },
    { name: 'status', description: 'Check local inference and voice status' },
  ];
  try {
    await client.application.commands.set(commands, guildId || undefined);
    console.log('Discord connected and commands registered.');
  } catch (error) {
    console.error('Discord command registration:', error.message);
    process.exitCode = 1;
    client.destroy();
  }
});

client.on(Events.InteractionCreate, async (interaction) => {
  if (!interaction.isChatInputCommand() || interaction.user.id !== owner) return;
  try {
    await interaction.deferReply({ flags: interaction.inGuild() ? MessageFlags.Ephemeral : undefined });
    switch (interaction.commandName) {
      case 'join': {
        const member = await interaction.guild?.members.fetch(owner);
        const channel = member?.voice.channel;
        if (channel?.type !== ChannelType.GuildVoice) throw new Error('Join a regular voice channel first.');
        if (channel.members.some((occupant) => ![owner, client.user.id].includes(occupant.id))) {
          throw new Error('Use a voice channel occupied only by you.');
        }
        if (!channel.joinable || !channel.speakable) throw new Error('The bot needs Connect and Speak permissions.');
        if (voice?.channelId === channel.id && voice.connection.state.status === VoiceConnectionStatus.Ready) {
          await interaction.editReply('Already listening to you.');
          break;
        }
        leave();
        const connection = joinVoiceChannel({ channelId: channel.id, guildId: channel.guild.id,
          adapterCreator: channel.guild.voiceAdapterCreator, selfDeaf: false, selfMute: false });
        const session = { connection, channelId: channel.id, guildId: channel.guild.id };
        connection.on('error', (error) => console.error('Voice connection:', error.message));
        voice = session;
        try {
          await entersState(connection, VoiceConnectionStatus.Ready, 15_000);
          if (voice !== session) throw new Error('Voice session ended.');
        } catch (error) {
          if (voice === session) leave();
          throw error;
        }
        connection.on(VoiceConnectionStatus.Disconnected, () => {
          if (voice === session) leave();
        });
        connection.subscribe(player);
        connection.receiver.speaking.on('start', (id) => void capture(session, id));
        await interaction.editReply('Joined. I listen for your voice only.');
        break;
      }
      case 'leave':
        leave();
        await interaction.editReply('Voice session ended.');
        break;
      case 'reset':
        await enqueue(() => previous.clear());
        await interaction.editReply('Conversation context cleared.');
        break;
      case 'status': {
        const status = await api('/health');
        const mediaReady = await fetch(mediaBackend + '/health', { signal: AbortSignal.timeout(3000) })
          .then((response) => response.ok, () => false);
        await interaction.editReply(
          `MaintiDoc: ${status.status === 'ok' ? 'ready' : 'unavailable'} · Audio: ${mediaReady ? 'ready' : 'unavailable'} · ` +
          `Voice: ${voice?.connection.state.status ?? 'disconnected'}`);
        break;
      }
    }
  } catch (error) {
    console.error('Command:', error.message);
    if (interaction.deferred) await interaction.editReply(error.message).catch(() => {});
  }
});

export async function handleMessage(message) {
  if (message.author.bot || message.author.id !== owner) return;
  if (message.guildId && message.channelId !== textChannel && !message.mentions.users.has(client.user?.id)) return;
  const replyToOwner = (content) => message.guildId ? message.author.send(content) : message.reply(content);
  try {
    await enqueue(async () => {
      let text = message.content.replace(new RegExp(`<@!?${client.user?.id}>`, 'g'), '').trim();
      let transcript;
      let language;
      const attachments = [...message.attachments.values()];
      const image = attachments.find((a) => /^image\//.test(a.contentType ?? '') || /\.(png|jpe?g|webp|gif)$/i.test(a.name));
      const audio = attachments.find((a) => /^audio\//.test(a.contentType ?? '') || /\.(ogg|opus|wav|mp3|m4a|flac|webm)$/i.test(a.name));
      if (audio) {
        const speech = await api('/transcribe', await download(audio, 12 * 1024 * 1024));
        if (!speech.text) throw new Error('No speech detected.');
        transcript = speech.text;
        language = speech.language;
        text = [text, normalizeSpokenAlarm(transcript)].filter(Boolean).join('\n');
      }
      const video = attachments.find((a) => /^video\//.test(a.contentType ?? '') || /\.(mp4|mov|mkv)$/i.test(a.name));
      if (!text && !image && !video) return;
      const encoded = image ? (await download(image, 6 * 1024 * 1024)).toString('base64') : video ? (await api('/frames', await download(video, 20 * 1024 * 1024), true)).toString('base64') : undefined;
      if (encoded && !text) text = 'What relevant information can you verify about this image in the manual?';
      const answerResult = await answer(text, encoded, message.channelId, false, language);
      const reply = { content: answerResult.text.slice(0, 2000) };
      if (audio) {
        try {
          const spoken = (answerResult.speech || reply.content).slice(0, 2000);
          reply.files = [{ attachment: await api('/speak', { text: spoken, language }, true), name: 'reply.ogg' }];
          sendVoiceDebug(transcript, text, spoken, language);
        } catch (error) {
          console.error('Speech reply:', error.message);
        }
      }
      await replyToOwner(reply);
    });
  } catch (error) {
    await replyToOwner(error.message).catch(() => {});
  }
}
client.on(Events.MessageCreate, handleMessage);

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.once(signal, () => {
    leave();
    client.destroy();
  });
}
client.on(Events.Error, (error) => console.error('Discord:', error.message));
if (process.env.MAINTIDOC_MOCK_DISCORD !== '1') await client.login(token).catch((error) => {
  console.error('Discord login:', error.message);
  client.destroy();
  process.exitCode = 1;
});
