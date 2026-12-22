// Speech-to-text worker. Runs Whisper in the browser, in two passes for the best quality:
//   1. whisper-tiny (word timestamps, hosted with the site): accurate *timing* for every word
//   2. whisper-large-v3-turbo (from the Hugging Face hub, WebGPU when available): accurate *words*
// The page aligns pass 2's words to pass 1's timings (see captions.js).
import { pipeline, env } from "./lib/transformers.min.js";
import "./captions.js";

const R = self.ReelCaptions;
env.allowLocalModels = true;
env.localModelPath = new URL("./models/", import.meta.url).href;
env.allowRemoteModels = true;      // the large model is fetched from huggingface.co and cached by the browser
env.useBrowserCache = true;
env.backends.onnx.wasm.wasmPaths = new URL("./lib/", import.meta.url).href;

const MODELS = {
  fast: "onnx-community/whisper-tiny_timestamped",
  best: "onnx-community/whisper-large-v3-turbo_timestamped",
};
const loaded = {};

async function gpuInfo() {
  try { const a = await navigator.gpu?.requestAdapter(); return a ? { f16: a.features.has("shader-f16") } : null; }
  catch { return null; }
}

async function load(kind, post) {
  if (loaded[kind]) return loaded[kind];
  let opts;
  if (kind === "fast") {
    // full-precision encoder: the quantized one garbles words
    opts = { dtype: { encoder_model: "fp32", decoder_model_merged: "q8" }, device: "wasm" };
  } else {
    const gpu = await gpuInfo(), q = gpu?.f16 ? "q4f16" : "q4";
    opts = { dtype: { encoder_model: q, decoder_model_merged: q }, device: gpu ? "webgpu" : "wasm" };
    post({ type: "device", device: opts.device });
  }
  loaded[kind] = await pipeline("automatic-speech-recognition", MODELS[kind], {
    ...opts, progress_callback: p => post({ type: "progress", stage: kind, ...p }),
  });
  return loaded[kind];
}

self.onmessage = async ({ data }) => {
  const post = m => self.postMessage(m);
  const { audio, mode } = data, language = data.language || null;
  const opts = { chunk_length_s: 30, stride_length_s: 5, language, task: "transcribe" };
  try {
    const fast = await load("fast", post);
    post({ type: "status", stage: "fast", text: mode === "best" ? "Pass 1 of 2: timing each word…" : "Listening for words…" });
    const timed = R.fromChunks((await fast(audio, { ...opts, return_timestamps: "word" })).chunks || []);
    if (mode !== "best") return post({ type: "done", words: timed, engine: "fast" });

    const best = await load("best", post);
    post({ type: "status", stage: "best", text: "Pass 2 of 2: transcribing with the large model…" });
    const out = await best(audio, { ...opts, return_timestamps: true });
    const words = R.align(R.fromSegments(out.chunks || [], audio.length / 16000), timed);
    post({ type: "done", words, engine: "best" });
  } catch (e) {
    post({ type: "error", message: String(e?.message || e) });
  }
};
