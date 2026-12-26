// Reel Remix caption tools: pure functions shared by the page and the speech worker.
// Words are {text, s, e} with times in seconds.
(() => {
  const norm = w => w.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^\p{L}\p{N}']/gu, "");

  function lev(a, b) {
    if (a === b) return 0;
    let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
      const cur = [i];
      for (let j = 1; j <= b.length; j++)
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = cur;
    }
    return prev[b.length];
  }
  const sim = (a, b) => (!a || !b ? 0 : 1 - lev(a, b) / Math.max(a.length, b.length));

  // Whisper word chunks -> words. A chunk without a leading space continues the previous word.
  function fromChunks(chunks) {
    const out = [];
    for (const c of chunks) {
      const t = String(c.text || ""), s = c.timestamp?.[0] ?? 0, e = c.timestamp?.[1] ?? s;
      if (out.length && t && !/^\s/.test(t)) { const p = out[out.length - 1]; p.text += t; p.e = Math.max(p.e, e); }
      else if (t.trim()) out.push({ text: t.trim(), s, e });
    }
    return out;
  }

  // Sentence-level chunks -> words, spread across each chunk by length (rough timing only).
  function fromSegments(chunks, dur) {
    const out = [];
    for (const c of chunks) {
      const s = c.timestamp?.[0] ?? 0, e = c.timestamp?.[1] ?? dur;
      const ws = String(c.text || "").trim().split(/\s+/).filter(Boolean);
      const total = ws.reduce((a, w) => a + w.length + 1, 0) || 1;
      let t = s;
      for (const w of ws) { const d = (e - s) * (w.length + 1) / total; out.push({ text: w, s: t, e: t + d, rough: true }); t += d; }
    }
    return out;
  }

  // Give the accurate text (from the large model) the accurate word times (from the small one),
  // by aligning the two word sequences with an edit-distance table, as WhisperX-style tools do.
  function align(textWords, timeWords) {
    const A = textWords.map(w => norm(w.text)), B = timeWords.map(w => norm(w.text));
    const n = A.length, m = B.length;
    if (!n) return [];
    if (!m) return textWords.map(w => ({ text: w.text, s: w.s, e: w.e }));
    const cost = (i, j) => (A[i] === B[j] ? 0 : sim(A[i], B[j]) >= 0.5 ? 0.6 : 1.6);
    const D = Array.from({ length: n + 1 }, (_, i) => new Float32Array(m + 1).fill(0).map((_, j) => (i === 0 ? j : j === 0 ? i : 0)));
    for (let i = 1; i <= n; i++) for (let j = 1; j <= m; j++)
      D[i][j] = Math.min(D[i - 1][j] + 1, D[i][j - 1] + 1, D[i - 1][j - 1] + cost(i - 1, j - 1));
    const match = new Array(n).fill(-1);
    for (let i = n, j = m; i > 0 && j > 0;) {
      const c = cost(i - 1, j - 1);
      if (Math.abs(D[i][j] - (D[i - 1][j - 1] + c)) < 1e-6) { if (c < 1) match[i - 1] = j - 1; i--; j--; }
      else if (Math.abs(D[i][j] - (D[i - 1][j] + 1)) < 1e-6) i--;
      else j--;
    }
    const matched = match.filter(x => x >= 0).length;
    if (matched < Math.max(2, n * 0.25)) return textWords.map(w => ({ text: w.text, s: w.s, e: w.e }));
    const out = textWords.map((w, i) => match[i] >= 0 ? { text: w.text, s: timeWords[match[i]].s, e: timeWords[match[i]].e } : { text: w.text, s: null, e: null, fs: w.s, fe: w.e });
    // fill unmatched runs between matched neighbours, by word length
    for (let i = 0; i < n;) {
      if (out[i].s !== null) { i++; continue; }
      let j = i; while (j < n && out[j].s === null) j++;
      const left = i > 0 ? out[i - 1].e : Math.min(out[i].fs, j < n ? out[j].s : Infinity);
      const right = j < n ? out[j].s : Math.max(out[j - 1].fe, left);
      const run = out.slice(i, j), total = run.reduce((a, w) => a + w.text.length + 1, 0);
      let t = left; const span = Math.max(0, right - left);
      for (const w of run) { const d = span * (w.text.length + 1) / total; w.s = t; w.e = t + d; t += d; }
      i = j;
    }
    for (let i = 1; i < n; i++) if (out[i].s < out[i - 1].s) out[i].s = out[i - 1].s;
    return out.map(w => ({ text: w.text, s: w.s, e: Math.max(w.e, w.s) }));
  }

  // Drop non-speech tags Whisper writes for music: [Music], (upbeat music), ♪ …
  function clean(words) {
    const out = []; let depth = 0;
    for (const w of words) {
      const t = w.text.trim();
      const open = (t.match(/[[(]/g) || []).length, close = (t.match(/[\])]/g) || []).length;
      if (depth > 0 || open) { depth = Math.max(0, depth + open - close); continue; }
      if (close) continue;
      const x = t.replace(/[♪♫*]/g, "").trim();
      if (x) out.push({ ...w, text: x });
    }
    const all = out.map(w => w.text).join(" ");
    return /^(thank you( for watching)?|thanks for watching|you|bye|\.+)[.!]?$/i.test(all) ? [] : out;
  }

  // Glossary: correct near-misses of names and terms the listener supplies ("Fuji film" -> "Fujifilm").
  function applyGlossary(words, terms) {
    let out = words.slice();
    for (const term of terms.map(t => t.trim()).filter(Boolean)) {
      const tn = norm(term.replace(/\s+/g, "")), parts = term.split(/\s+/).length;
      if (!tn) continue;
      for (let i = 0; i < out.length; i++) {
        let best = null;
        for (let k = 1; k <= Math.min(parts + 2, 5) && i + k <= out.length; k++) {
          const win = out.slice(i, i + k), wn = win.map(w => norm(w.text)).join("");
          if (!wn || wn[0] !== tn[0]) continue;
          const sc = sim(wn, tn), need = tn.length <= 4 ? 1 : tn.length <= 7 ? 0.8 : 0.72;
          if (sc >= need && (!best || sc > best.sc)) best = { k, sc };
        }
        if (best) {
          const win = out.slice(i, i + best.k), tail = (win[win.length - 1].text.match(/[.,!?;:…]+$/) || [""])[0];
          out.splice(i, best.k, { text: term + tail, s: win[0].s, e: win[win.length - 1].e });
        }
      }
    }
    return out;
  }

  // Words -> captions, like subtitle tools: split into sentences (and at pauses), then cut each
  // sentence into balanced lines under the character limit, preferring commas and avoiding
  // lines that end on a weak word ("the", "and", "of"…) or leave a one-word orphan.
  const WEAK = new Set("a an the and or but to of on in at for with by from as is was my your our their his her its that".split(" "));
  function group(words, { maxChars = 32, start = 0, duration = Infinity } = {}) {
    const ws = words.map(w => ({ ...w, s: w.s - start, e: w.e - start })).filter(w => w.e > 0 && w.s < duration);
    const sentences = []; let cur = [];
    ws.forEach((w, i) => {
      if (cur.length && w.s - cur[cur.length - 1].e > 0.6) { sentences.push(cur); cur = []; }
      cur.push(w);
      if (/[.!?…]["”']?$/.test(w.text) || i === ws.length - 1) { sentences.push(cur); cur = []; }
    });
    if (cur.length) sentences.push(cur);
    const len = a => a.map(x => x.text).join(" ").length;
    const caps = [];
    for (const sent of sentences) {
      const total = len(sent);
      if (total <= maxChars) { caps.push(sent); continue; }
      const target = total / Math.ceil(total / maxChars), lines = [];
      let line = [];
      for (let i = 0; i < sent.length; i++) {
        const w = sent[i];
        if (line.length && len(line.concat(w)) > Math.min(maxChars, target * 1.2)) {
          const moved = []; // don't end a line on a weak word if it can move down
          while (line.length > 1 && WEAK.has(norm(line[line.length - 1].text)) && len(line.slice(0, -1)) >= target * 0.45) moved.unshift(line.pop());
          lines.push(line); line = moved;
        }
        line.push(w);
        if (/[,;:—]$/.test(w.text) && len(line) >= target * 0.6 && i < sent.length - 1) { lines.push(line); line = []; }
      }
      if (line.length) {
        const prev = lines[lines.length - 1]; // fold a short orphan back when it still fits comfortably
        if (prev && (line.length === 1 || len(line) < 8) && len(prev.concat(line)) <= maxChars * 1.25) prev.push(...line);
        else lines.push(line);
      }
      caps.push(...lines);
    }
    return caps.map((c, i) => {
      const s = Math.max(0, c[0].s), next = caps[i + 1]?.[0].s ?? duration;
      let e = Math.max(c[c.length - 1].e + 0.3, s + 0.8);
      e = Math.min(e, next - 0.05, duration);
      return { s, e: Math.max(e, s + 0.2), text: c.map(x => x.text).join(" ").replace(/[,.;:]+$/, "") };
    });
  }

  // Spoken poetry: split a timed transcript into the lines the reader speaks. A line ends at a pause,
  // at the end of a sentence, or at a comma followed by a short breath.
  function poemLines(words, { pause = 0.35, maxChars = 64 } = {}) {
    const lines = []; let cur = [];
    words.forEach((w, i) => {
      const prev = cur[cur.length - 1], gap = prev ? w.s - prev.e : 0;
      const brk = prev && (gap >= pause || /[.!?…]["”']?$/.test(prev.text) || (/[,;:—]$/.test(prev.text) && gap >= 0.15)
        || cur.map(x => x.text).concat(w.text).join(" ").length > maxChars);
      if (brk) { lines.push(cur); cur = []; }
      cur.push(w);
    });
    if (cur.length) lines.push(cur);
    return lines.map(l => l.map(w => w.text).join(" "));
  }

  // Time each line of a poem (exact text, one caption per line) against a timed transcript:
  // the poem's words are aligned to the transcript's words, then gathered back into their lines.
  function timeLines(lines, words, { start = 0, duration = Infinity } = {}) {
    lines = lines.map(l => l.trim()).filter(Boolean);
    if (!lines.length || !words.length) return [];
    const t0 = words[0].s, t1 = words[words.length - 1].e;
    const pw = [];
    lines.forEach((l, li) => l.split(/\s+/).forEach(w => pw.push({ text: w, li })));
    const total = pw.reduce((a, w) => a + w.text.length + 1, 0);
    let t = t0;
    for (const w of pw) { const d = (t1 - t0) * (w.text.length + 1) / total; w.s = t; w.e = t + d; t += d; }
    const timed = align(pw, words);
    const caps = lines.map((text, li) => {
      const ws = timed.filter((_, i) => pw[i].li === li);
      return { text, s: ws[0].s - start, e: ws[ws.length - 1].e - start };
    });
    return caps.map((c, i) => {
      const next = caps[i + 1] ? caps[i + 1].s : duration;
      const e = Math.min(Math.max(c.e + 0.4, c.s + 0.8), next - 0.05, duration);
      return { text: c.text, s: Math.max(0, c.s), e };
    }).filter(c => c.e > 0 && c.s < duration && c.e > c.s);
  }

  const srtTime = t => { const ms = Math.round(Math.max(0, t) * 1000); const h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, s = Math.floor(ms / 1000) % 60; return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")},${String(ms % 1000).padStart(3, "0")}`; };
  const toSRT = caps => caps.map((c, i) => `${i + 1}\n${srtTime(c.s)} --> ${srtTime(c.e)}\n${c.text.replace(/ \/ /g, "\n")}\n`).join("\n");
  function parseSRT(text) {
    const t = s => { const m = s.trim().match(/(?:(\d+):)?(\d+):(\d+)[,.](\d+)/); return m ? (+m[1] || 0) * 3600 + +m[2] * 60 + +m[3] + +m[4].padEnd(3, "0").slice(0, 3) / 1000 : NaN; };
    return text.replace(/\r/g, "").split(/\n\s*\n/).map(b => {
      const lines = b.trim().split("\n"), k = lines.findIndex(l => l.includes("-->"));
      if (k < 0) return null;
      const [a, z] = lines[k].split("-->");
      const body = lines.slice(k + 1).join(" / ").replace(/<[^>]+>/g, "").trim();
      return body && isFinite(t(a)) && isFinite(t(z)) ? { s: t(a), e: t(z), text: body } : null;
    }).filter(Boolean);
  }

  self.ReelCaptions = { norm, sim, fromChunks, fromSegments, align, clean, applyGlossary, group, poemLines, timeLines, toSRT, parseSRT };
})();
