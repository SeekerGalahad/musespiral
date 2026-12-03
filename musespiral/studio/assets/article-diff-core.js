/*! 段落分段 Myers O(ND) Diff 纯函数引擎（A3.1；零 DOM 依赖，支持 200k+ 字符）。 */
(function (root) {
'use strict';
/*__DIFF_BEGIN__*/
function detectEol(text) {
  var s = String(text == null ? '' : text);
  var crlf = 0, lf = 0, i = 0;
  for (; i < s.length; i++) {
    if (s.charCodeAt(i) === 10) {
      if (i > 0 && s.charCodeAt(i - 1) === 13) crlf++;
      else lf++;
    }
  }
  return (crlf > 0 && crlf >= lf) ? '\r\n' : '\n';
}

function splitLinesLF(text) {
  var norm = String(text == null ? '' : text).replace(/\r\n/g, '\n');
  if (!norm) return { lines: [], trailingNl: false };
  var trailingNl = norm.charCodeAt(norm.length - 1) === 10;
  var lines = trailingNl ? norm.slice(0, -1).split('\n') : norm.split('\n');
  return { lines: lines, trailingNl: trailingNl };
}

function fnv1aLines(lines, start, end) {
  var h = 0x811c9dc5;
  for (var i = start; i < end; i++) {
    var s = lines[i];
    for (var j = 0; j < s.length; j++) {
      h ^= s.charCodeAt(j);
      h = Math.imul(h, 0x01000193);
    }
    h ^= 10;
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

function splitBlocks(lines) {
  var blocks = [];
  var n = lines.length;
  var i = 0;
  while (i < n) {
    var line = lines[i];
    // 围栏代码块原子化
    if (/^```/.test(line)) {
      var s0 = i;
      i++;
      while (i < n && !/^```/.test(lines[i])) i++;
      if (i < n) i++;
      blocks.push({ start: s0, end: i, hash: fnv1aLines(lines, s0, i) });
      continue;
    }
    // :::video 容器原子化
    if (/^:::video\b/.test(line)) {
      var v0 = i;
      i++;
      while (i < n && !/^:::[ \t]*$/.test(lines[i])) i++;
      if (i < n) i++;
      blocks.push({ start: v0, end: i, hash: fnv1aLines(lines, v0, i) });
      continue;
    }
    // 空行段
    if (!line.trim()) {
      var b0 = i;
      while (i < n && !lines[i].trim()) i++;
      blocks.push({ start: b0, end: i, hash: fnv1aLines(lines, b0, i) });
      continue;
    }
    // 普通段落：直到空行或围栏/容器起点
    var p0 = i;
    i++;
    while (i < n && lines[i].trim() && !/^```/.test(lines[i]) && !/^:::video\b/.test(lines[i])) {
      i++;
    }
    blocks.push({ start: p0, end: i, hash: fnv1aLines(lines, p0, i) });
  }
  return blocks;
}

function myersDiff(a, b, eq, maxD) {
  var N = a.length;
  var M = b.length;
  if (N === 0 && M === 0) return [];
  if (N === 0) return [{ op: 'insert', aStart: 0, aEnd: 0, bStart: 0, bEnd: M }];
  if (M === 0) return [{ op: 'delete', aStart: 0, aEnd: N, bStart: 0, bEnd: 0 }];

  // 前后缀公共段裁剪，极大加速局部修改
  var prefix = 0;
  while (prefix < N && prefix < M && eq(a[prefix], b[prefix])) prefix++;
  var suffix = 0;
  while (
    suffix < N - prefix &&
    suffix < M - prefix &&
    eq(a[N - 1 - suffix], b[M - 1 - suffix])
  ) {
    suffix++;
  }

  var aMidLen = N - prefix - suffix;
  var bMidLen = M - prefix - suffix;
  var ops = [];
  if (prefix > 0) {
    ops.push({ op: 'equal', aStart: 0, aEnd: prefix, bStart: 0, bEnd: prefix });
  }

  if (aMidLen === 0 && bMidLen > 0) {
    ops.push({ op: 'insert', aStart: prefix, aEnd: prefix, bStart: prefix, bEnd: prefix + bMidLen });
  } else if (bMidLen === 0 && aMidLen > 0) {
    ops.push({ op: 'delete', aStart: prefix, aEnd: prefix + aMidLen, bStart: prefix, bEnd: prefix });
  } else if (aMidLen > 0 && bMidLen > 0) {
    var limit = Math.min(maxD || 2048, aMidLen + bMidLen);
    var offset = limit;
    var vLen = 2 * limit + 1;
    var v = new Int32Array(vLen);
    var trace = [];
    var foundD = -1;

    for (var d = 0; d <= limit; d++) {
      var snap = new Int32Array(2 * d + 1);
      for (var k = -d; k <= d; k += 2) {
        var x;
        if (k === -d || (k !== d && v[offset + k - 1] < v[offset + k + 1])) {
          x = v[offset + k + 1];
        } else {
          x = v[offset + k - 1] + 1;
        }
        var y = x - k;
        while (x < aMidLen && y < bMidLen && eq(a[prefix + x], b[prefix + y])) {
          x++;
          y++;
        }
        v[offset + k] = x;
        snap[k + d] = x;
        if (x >= aMidLen && y >= bMidLen) {
          foundD = d;
          break;
        }
      }
      trace.push(snap);
      if (foundD >= 0) break;
    }

    if (foundD < 0) {
      // 超出 maxD 保护阈值：折叠为整块 replace，避免退化卡顿
      ops.push({
        op: 'replace',
        aStart: prefix,
        aEnd: prefix + aMidLen,
        bStart: prefix,
        bEnd: prefix + bMidLen
      });
    } else {
      // 回溯最短编辑路径
      var steps = [];
      var cx = aMidLen;
      var cy = bMidLen;
      for (var rd = foundD; rd > 0; rd--) {
        var prevSnap = trace[rd - 1];
        var ck = cx - cy;
        var prevK;
        if (
          ck === -rd ||
          (ck !== rd && prevSnap[ck - 1 + (rd - 1)] < prevSnap[ck + 1 + (rd - 1)])
        ) {
          prevK = ck + 1;
        } else {
          prevK = ck - 1;
        }
        var prevX = prevSnap[prevK + (rd - 1)];
        var prevY = prevX - prevK;
        while (cx > prevX && cy > prevY) {
          steps.push({ op: 'equal', ax: cx - 1, bx: cy - 1 });
          cx--;
          cy--;
        }
        if (cx === prevX) {
          steps.push({ op: 'insert', ax: cx, bx: cy - 1 });
          cy--;
        } else {
          steps.push({ op: 'delete', ax: cx - 1, bx: cy });
          cx--;
        }
      }
      while (cx > 0 && cy > 0) {
        steps.push({ op: 'equal', ax: cx - 1, bx: cy - 1 });
        cx--;
        cy--;
      }
      steps.reverse();

      // 合并相邻同类步为区间
      var cur = null;
      for (var si = 0; si < steps.length; si++) {
        var st = steps[si];
        var a0 = prefix + st.ax;
        var b0 = prefix + st.bx;
        var a1 = st.op === 'insert' ? a0 : a0 + 1;
        var b1 = st.op === 'delete' ? b0 : b0 + 1;
        if (cur && cur.op === st.op) {
          cur.aEnd = a1;
          cur.bEnd = b1;
        } else {
          if (cur) ops.push(cur);
          cur = { op: st.op, aStart: a0, aEnd: a1, bStart: b0, bEnd: b1 };
        }
      }
      if (cur) ops.push(cur);
    }
  }

  if (suffix > 0) {
    ops.push({ op: 'equal', aStart: N - suffix, aEnd: N, bStart: M - suffix, bEnd: M });
  }
  return ops;
}

function coalesceChanges(ops) {
  var out = [];
  for (var i = 0; i < ops.length; i++) {
    var op = ops[i];
    if (op.op === 'equal') {
      out.push(op);
      continue;
    }
    var prev = out.length ? out[out.length - 1] : null;
    if (prev && prev.op !== 'equal') {
      prev.op = 'replace';
      prev.aEnd = op.aEnd;
      prev.bEnd = op.bEnd;
    } else {
      out.push({
        op: op.op,
        aStart: op.aStart,
        aEnd: op.aEnd,
        bStart: op.bStart,
        bEnd: op.bEnd
      });
    }
  }
  return out;
}

function computeHunks(oldText, newText, contextLines) {
  var ctx = typeof contextLines === 'number' && contextLines >= 0 ? contextLines : 2;
  var oldSplit = splitLinesLF(oldText);
  var newSplit = splitLinesLF(newText);
  var oldLines = oldSplit.lines;
  var newLines = newSplit.lines;

  var oldBlocks = splitBlocks(oldLines);
  var newBlocks = splitBlocks(newLines);

  function blockEq(ba, bb) {
    if (ba.hash !== bb.hash) return false;
    var len = ba.end - ba.start;
    if (len !== bb.end - bb.start) return false;
    for (var k = 0; k < len; k++) {
      if (oldLines[ba.start + k] !== newLines[bb.start + k]) return false;
    }
    return true;
  }

  var blockOps = coalesceChanges(myersDiff(oldBlocks, newBlocks, blockEq, 2048));
  var rawHunks = [];

  for (var bi = 0; bi < blockOps.length; bi++) {
    var bop = blockOps[bi];
    if (bop.op === 'equal') continue;

    var oLineStart = bop.aStart < oldBlocks.length ? oldBlocks[bop.aStart].start : oldLines.length;
    var oLineEnd = bop.aEnd > bop.aStart ? oldBlocks[bop.aEnd - 1].end : oLineStart;
    var nLineStart = bop.bStart < newBlocks.length ? newBlocks[bop.bStart].start : newLines.length;
    var nLineEnd = bop.bEnd > bop.bStart ? newBlocks[bop.bEnd - 1].end : nLineStart;

    if (oLineStart === oLineEnd || nLineStart === nLineEnd) {
      rawHunks.push({
        oldStart: oLineStart,
        oldEnd: oLineEnd,
        newStart: nLineStart,
        newEnd: nLineEnd
      });
    } else {
      var oSlice = oldLines.slice(oLineStart, oLineEnd);
      var nSlice = newLines.slice(nLineStart, nLineEnd);
      var lineOps = coalesceChanges(
        myersDiff(oSlice, nSlice, function (x, y) { return x === y; }, 2048)
      );
      for (var li = 0; li < lineOps.length; li++) {
        var lop = lineOps[li];
        if (lop.op === 'equal') continue;
        rawHunks.push({
          oldStart: oLineStart + lop.aStart,
          oldEnd: oLineStart + lop.aEnd,
          newStart: nLineStart + lop.bStart,
          newEnd: nLineStart + lop.bEnd
        });
      }
    }
  }

  var hunks = [];
  for (var hi = 0; hi < rawHunks.length; hi++) {
    var rh = rawHunks[hi];
    var oL = oldLines.slice(rh.oldStart, rh.oldEnd);
    var nL = newLines.slice(rh.newStart, rh.newEnd);
    var kind = oL.length && nL.length ? 'replace' : (nL.length ? 'insert' : 'delete');
    hunks.push({
      id: 'h-' + hi,
      index: hi,
      kind: kind,
      oldStart: rh.oldStart,
      oldEnd: rh.oldEnd,
      newStart: rh.newStart,
      newEnd: rh.newEnd,
      oldLines: oL,
      newLines: nL,
      contextBefore: oldLines.slice(Math.max(0, rh.oldStart - ctx), rh.oldStart),
      contextAfter: oldLines.slice(rh.oldEnd, Math.min(oldLines.length, rh.oldEnd + ctx)),
      status: 'pending'
    });
  }
  return hunks;
}

function buildMergedText(oldText, hunks) {
  var eol = detectEol(oldText);
  var split = splitLinesLF(oldText);
  var oldLines = split.lines;
  var trailingNl = split.trailingNl;
  var sorted = (Array.isArray(hunks) ? hunks.slice() : []).sort(function (a, b) {
    return a.oldStart - b.oldStart;
  });

  var out = [];
  var cursor = 0;
  for (var i = 0; i < sorted.length; i++) {
    var h = sorted[i];
    if (h.oldStart > cursor) {
      for (var k = cursor; k < h.oldStart; k++) out.push(oldLines[k]);
    }
    if (h.status === 'accepted') {
      for (var j = 0; j < h.newLines.length; j++) out.push(h.newLines[j]);
    } else {
      for (var m = h.oldStart; m < h.oldEnd; m++) out.push(oldLines[m]);
    }
    cursor = h.oldEnd;
  }
  for (var r = cursor; r < oldLines.length; r++) out.push(oldLines[r]);
  if (!out.length) return '';
  return out.join(eol) + (trailingNl ? eol : '');
}

function hunksToPatchPayload(hunks) {
  return (Array.isArray(hunks) ? hunks : [])
    .filter(function (h) { return h && h.status === 'accepted'; })
    .sort(function (a, b) { return a.oldStart - b.oldStart; })
    .map(function (h) {
      return {
        old_start: h.oldStart,
        old_end: h.oldEnd,
        new_lines: h.newLines.slice()
      };
    });
}

// 纯 JS 同步 UTF-8 SHA-256（LF 归一化，与后端 body_sha256 逐字节一致，零 WebCrypto 依赖）
var _SHA_K = [
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
];

function _utf8Bytes(str) {
  var out = [];
  for (var i = 0; i < str.length; i++) {
    var c = str.charCodeAt(i);
    if (c < 0x80) {
      out.push(c);
    } else if (c < 0x800) {
      out.push(0xc0 | (c >> 6), 0x80 | (c & 0x3f));
    } else if (c >= 0xd800 && c <= 0xdbff && i + 1 < str.length) {
      var c2 = str.charCodeAt(++i);
      var cp = 0x10000 + (((c & 0x3ff) << 10) | (c2 & 0x3ff));
      out.push(
        0xf0 | (cp >> 18),
        0x80 | ((cp >> 12) & 0x3f),
        0x80 | ((cp >> 6) & 0x3f),
        0x80 | (cp & 0x3f)
      );
    } else {
      out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
    }
  }
  return out;
}

function sha256Hex(text) {
  var norm = String(text == null ? '' : text).replace(/\r\n/g, '\n');
  var bytes = _utf8Bytes(norm);
  var bitLen = bytes.length * 8;
  bytes.push(0x80);
  while ((bytes.length % 64) !== 56) bytes.push(0);
  var hi = Math.floor(bitLen / 0x100000000);
  var lo = bitLen >>> 0;
  bytes.push(
    (hi >>> 24) & 0xff, (hi >>> 16) & 0xff, (hi >>> 8) & 0xff, hi & 0xff,
    (lo >>> 24) & 0xff, (lo >>> 16) & 0xff, (lo >>> 8) & 0xff, lo & 0xff
  );
  var H = [
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
  ];
  var W = new Int32Array(64);
  for (var off = 0; off < bytes.length; off += 64) {
    for (var t = 0; t < 16; t++) {
      var p = off + t * 4;
      W[t] = (bytes[p] << 24) | (bytes[p + 1] << 16) | (bytes[p + 2] << 8) | bytes[p + 3];
    }
    for (t = 16; t < 64; t++) {
      var w15 = W[t - 15], w2 = W[t - 2];
      var s0 = ((w15 >>> 7) | (w15 << 25)) ^ ((w15 >>> 18) | (w15 << 14)) ^ (w15 >>> 3);
      var s1 = ((w2 >>> 17) | (w2 << 15)) ^ ((w2 >>> 19) | (w2 << 13)) ^ (w2 >>> 10);
      W[t] = (W[t - 16] + s0 + W[t - 7] + s1) | 0;
    }
    var a = H[0], b = H[1], c = H[2], d = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
    for (t = 0; t < 64; t++) {
      var S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      var ch = (e & f) ^ (~e & g);
      var t1 = (h + S1 + ch + _SHA_K[t] + W[t]) | 0;
      var S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      var maj = (a & b) ^ (a & c) ^ (b & c);
      var t2 = (S0 + maj) | 0;
      h = g; g = f; f = e; e = (d + t1) | 0;
      d = c; c = b; b = a; a = (t1 + t2) | 0;
    }
    H[0] = (H[0] + a) | 0; H[1] = (H[1] + b) | 0; H[2] = (H[2] + c) | 0; H[3] = (H[3] + d) | 0;
    H[4] = (H[4] + e) | 0; H[5] = (H[5] + f) | 0; H[6] = (H[6] + g) | 0; H[7] = (H[7] + h) | 0;
  }
  var hex = '';
  for (var hi2 = 0; hi2 < 8; hi2++) {
    hex += ('00000000' + (H[hi2] >>> 0).toString(16)).slice(-8);
  }
  return hex;
}
/*__DIFF_END__*/

var api = {
  detectEol: detectEol,
  splitLinesLF: splitLinesLF,
  splitBlocks: splitBlocks,
  myersDiff: myersDiff,
  computeHunks: computeHunks,
  buildMergedText: buildMergedText,
  hunksToPatchPayload: hunksToPatchPayload,
  sha256Hex: sha256Hex
};
if (typeof module === 'object' && module && module.exports) module.exports = api;
if (root) root.__msDiffCore = api;
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
