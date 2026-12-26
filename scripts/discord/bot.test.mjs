import { test } from 'node:test';
import assert from 'node:assert/strict';
import { generateDependencyReport } from '@discordjs/voice';

process.env.MAINTIDOC_MOCK_DISCORD = '1';
process.env.DISCORD_USER_ID = '123456789012345678';
process.env.MAINTIDOC_DISCORD_API_TOKEN = 'mock-adapter-test';
process.env.MAINTIDOC_DISCORD_DOCUMENT = 'manuals/test.pdf';
const { handleMessage } = await import('./bot.mjs');

test('only the configured owner reaches the API and receives citations', async (context) => {
  const calls = [];
  const replies = [];
  context.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([url, options]);
    return Response.json({ response: 'Document answer', citations: ['doc'],
      evidence: [{ id: 'doc', page: 5 }] });
  });
  const base = { content: 'What does AL-03 mean?', channelId: 'dm', attachments: new Map(),
    reply: async (answer) => replies.push(answer) };
  await handleMessage({ ...base, author: { id: 'unauthorized' } });
  assert.equal(calls.length, 0);
  await handleMessage({ ...base, author: { id: process.env.DISCORD_USER_ID } });
  assert.equal(calls.length, 1);
  assert.equal(calls[0][1].headers.Authorization, 'Bearer mock-adapter-test');
  assert.match(replies[0].content, /test\.pdf, p\. 5/);
});

test('voice note and recording are sent through media then grounded search', async (context) => {
  const calls = [];
  context.mock.method(globalThis, 'fetch', async (url, options) => {
    url = String(url);
    calls.push(url);
    if (url.startsWith('https://cdn.discordapp.com')) return new Response('attachment');
    if (url.endsWith('/transcribe')) return Response.json({ text: 'What is AL-03?' });
    if (url.endsWith('/speak')) return new Response('OggS');
    if (url.endsWith('/frames')) return new Response('thumbnail');
    assert.equal(JSON.parse(options.body).file, 'manuals/test.pdf');
    return Response.json({ response: 'Grounded answer', evidence: [], citations: [] });
  });
  const replies = [];
  const message = { author: { id: process.env.DISCORD_USER_ID }, channelId: 'dm',
    content: '', reply: async (answer) => replies.push(answer) };
  await handleMessage({ ...message, attachments: new Map([['audio',
    { size: 10, name: 'note.ogg', url: 'https://cdn.discordapp.com/note.ogg' }]]) });
  assert.equal(replies[0].files?.[0]?.name, 'reply.ogg', JSON.stringify(replies));
  await handleMessage({ ...message, attachments: new Map([['video',
    { size: 10, name: 'clip.mp4', url: 'https://cdn.discordapp.com/clip.mp4' }]]) });
  assert.ok(calls.some((url) => url.endsWith('/frames')));
  assert.equal(replies[1].content, 'Grounded answer');
  assert.match(generateDependencyReport(), /@snazzah\/davey: \d/);
});

test('explicit ticket lookup labels demo data as synthetic', async (context) => {
  context.mock.method(globalThis, 'fetch', async (url) => {
    assert.ok(url.endsWith('/api/maintenance'));
    return Response.json({ synthetic: true, tickets: [] });
  });
  let response;
  await handleMessage({ author: { id: process.env.DISCORD_USER_ID }, channelId: 'dm',
    content: '!tickets SAN-LAB-2000', attachments: new Map(), reply: async (text) => { response = text; } });
  assert.match(response.content, /Synthetic maintenance records/);
});

