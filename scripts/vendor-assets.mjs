// Vendors the MediaPipe vision runtime and the hand model into public/ so the
// app never touches a CDN at runtime.
//
// This is not a tidiness thing. The app is used at an English camp in Pare on
// shared wifi; a cold CDN fetch of an 11 MB wasm blob is the difference between
// the camera coming up in 300 ms and the room giving up on it.
import { cp, mkdir, stat, readdir } from 'node:fs/promises';
import { createWriteStream } from 'node:fs';
import { pipeline } from 'node:stream/promises';
import { Readable } from 'node:stream';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const WASM_SRC = resolve(root, 'node_modules/@mediapipe/tasks-vision/wasm');
const WASM_DST = resolve(root, 'public/wasm');
const MODEL_DST = resolve(root, 'public/models/hand_landmarker.task');
const MODEL_URL =
  'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task';

const exists = async (path) => {
  try {
    await stat(path);
    return true;
  } catch {
    return false;
  }
};

if (await exists(WASM_SRC)) {
  await cp(WASM_SRC, WASM_DST, { recursive: true });
  const files = await readdir(WASM_DST);
  let bytes = 0;
  for (const f of files) bytes += (await stat(join(WASM_DST, f))).size;
  console.log(
    `vendor-assets: wasm runtime -> public/wasm (${files.length} files, ${(bytes / 1e6).toFixed(1)} MB)`,
  );
} else {
  console.warn('vendor-assets: @mediapipe/tasks-vision not installed, skipping wasm copy');
}

if (await exists(MODEL_DST)) {
  const { size } = await stat(MODEL_DST);
  console.log(`vendor-assets: hand_landmarker.task already present (${(size / 1e6).toFixed(1)} MB)`);
} else {
  await mkdir(dirname(MODEL_DST), { recursive: true });
  console.log('vendor-assets: downloading hand_landmarker.task');
  const res = await fetch(MODEL_URL);
  if (!res.ok || !res.body) throw new Error(`model download failed: ${res.status}`);
  await pipeline(Readable.fromWeb(res.body), createWriteStream(MODEL_DST));
  console.log('vendor-assets: hand_landmarker.task -> public/models');
}
