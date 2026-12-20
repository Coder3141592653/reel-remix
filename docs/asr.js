// Runs Whisper (speech-to-text) off the main thread, entirely in the browser.
import { pipeline, env } from "./lib/transformers.min.js";

env.allowRemoteModels = false;
env.allowLocalModels = true;
env.localModelPath = new URL("./models/", import.meta.url).href;
env.useBrowserCache = false;
env.backends.onnx.wasm.wasmPaths = new URL("./lib/", import.meta.url).href;
env.backends.onnx.wasm.numThreads = 1;

let asr = null;
self.onmessage = async ({ data }) => {
  try {
    asr ??= await pipeline("automatic-speech-recognition", "Xenova/whisper-tiny", {
      // full-precision encoder: the quantized one garbles words
      dtype: { encoder_model: "fp32", decoder_model_merged: "q8" }, device: "wasm",
      progress_callback: p => self.postMessage({ type: "progress", ...p }),
    });
    self.postMessage({ type: "status", text: "Listening…" });
    const out = await asr(data.audio, {
      return_timestamps: true, chunk_length_s: 30, stride_length_s: 5,
      language: data.language || null, task: "transcribe",
    });
    self.postMessage({ type: "done", chunks: out.chunks || [] });
  } catch (e) {
    self.postMessage({ type: "error", message: String(e?.message || e) });
  }
};
