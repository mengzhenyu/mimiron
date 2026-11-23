# -*- coding: utf-8 -*-
"""生成自包含的可折叠 JSON 查看页 output/infra_json_viewer.html."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "output" / "infra_64c413bd_room_dd48829c_292.json"
OUT = ROOT / "output" / "infra_json_viewer.html"

DATA = json.loads(SRC.read_text(encoding="utf-8"))
RECORDS = len(DATA["data"]) if isinstance(DATA, dict) and "data" in DATA else 0

HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>原始 JSON 查看器 · infra_64c413bd_room_dd48829c_292.json</title>
<style>
:root{--bg:#0e1424;--panel:#151d31;--line:#243049;--text:#dce3f2;--muted:#8b98b4;--key:#7cc4ff;--str:#a6e3a1;--num:#ffcf70;--bool:#ff9ecb;--null:#9aa4bb;--mark:#ffd166;}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"PingFang SC",monospace;font-size:13px}
.toolbar{position:sticky;top:0;z-index:5;background:rgba(21,29,49,.96);border-bottom:1px solid var(--line);padding:12px 18px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;backdrop-filter:blur(8px)}
.toolbar h1{font-size:14px;margin:0 12px 0 0;font-weight:600;color:#fff;font-family:-apple-system,"PingFang SC",sans-serif}
.toolbar .file{color:var(--muted);font-size:12px;font-family:-apple-system,"PingFang SC",sans-serif}
input#q{background:#0b1120;border:1px solid var(--line);color:var(--text);border-radius:8px;padding:7px 11px;min-width:260px;font-size:13px;outline:none}
input#q:focus{border-color:#3b82f6;box-shadow:0 0 0 3px rgba(59,130,246,.18)}
button{background:#1c2740;border:1px solid var(--line);color:#cbd5e1;border-radius:8px;padding:7px 12px;font-size:12.5px;cursor:pointer;font-family:inherit}
button:hover{border-color:#3b82f6;color:#93c5fd}
#hits{color:var(--muted);font-size:12px;margin-left:auto}
.wrap{padding:14px 18px 60px}
.node{position:relative}
.row{display:flex;align-items:flex-start;gap:6px;padding:2px 6px;border-radius:5px;line-height:1.7}
.row:hover{background:rgba(59,130,246,.08)}
.caret{width:14px;flex:0 0 14px;color:var(--muted);cursor:pointer;user-select:none;text-align:center}
.caret.leaf{visibility:hidden}
.key{color:var(--key);white-space:pre}
.idx{color:var(--muted)}
.colon{color:var(--muted)}
.preview{color:var(--muted);font-size:12px}
.val-str{color:var(--str);white-space:pre-wrap;word-break:break-all}
.val-num{color:var(--num)}
.val-bool{color:var(--bool)}
.val-null{color:var(--null)}
.children{margin-left:18px;border-left:1px dashed rgba(255,255,255,.08);padding-left:8px}
.children.collapsed{display:none}
mark{background:var(--mark);color:#111;border-radius:2px}
.legend{color:var(--muted);font-size:11.5px;padding:0 0 8px}
.badge{background:#1c2740;border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:11px;color:#93c5fd}
</style>
</head>
<body>
<div class="toolbar">
  <h1>JSON Viewer</h1>
  <span class="file">infra_64c413bd_room_dd48829c_292.json · __SIZE__</span>
  <span class="badge">data: __RECORDS__ 条</span>
  <span class="badge">total: __TOTAL__</span>
  <input id="q" placeholder="搜索字段名或值，例如 未初始化 / PWM1028MAN / status">
  <button id="expand">全部展开</button>
  <button id="collapse">全部折叠</button>
  <button id="reset">重置</button>
  <span id="hits"></span>
</div>
<div class="wrap">
  <div class="legend">点击箭头或行首三角展开/折叠；搜索会自动展开命中路径并高亮。</div>
  <div id="tree"></div>
</div>
<script>
const DATA = __DATA__;
const tree = document.getElementById("tree");
const qInput = document.getElementById("q");
const hitsEl = document.getElementById("hits");
const nodes = [];
const nodeByEl = new WeakMap();

function typeOf(v){ return v === null ? "null" : Array.isArray(v) ? "array" : typeof v; }
function typeTag(v){
  const t = typeOf(v);
  return t === "array" ? `Array(${v.length})` : t === "object" ? `{${Object.keys(v).length}}` : t;
}
function preview(v){
  const t = typeOf(v);
  if (t === "array") return `[ ${v.length} 项 ]`;
  if (t === "object") return `{ ${Object.keys(v).length} 个字段 }`;
  return "";
}

function buildNode(parentEl, key, value, depth, isIndex){
  const node = { el: document.createElement("div"), parent: parentEl.closest(".node"), depth };
  node.el.className = "node";
  const row = document.createElement("div");
  row.className = "row";
  const t = typeOf(value);
  const branch = t === "object" || t === "array";

  const caret = document.createElement("span");
  caret.className = "caret" + (branch ? "" : " leaf");
  caret.textContent = "▸";
  row.appendChild(caret);

  const keyEl = document.createElement("span");
  keyEl.className = isIndex ? "idx" : "key";
  keyEl.textContent = isIndex ? key : key;
  row.appendChild(keyEl);

  let valEl = null, childrenEl = null;
  if (branch) {
    const colon = document.createElement("span"); colon.className = "colon"; colon.textContent = ":";
    row.appendChild(colon);
    const pv = document.createElement("span"); pv.className = "preview"; pv.textContent = preview(value);
    row.appendChild(pv);
    childrenEl = document.createElement("div");
    childrenEl.className = "children";
    const entries = Array.isArray(value) ? value.map((v, i) => [String(i), v, true]) : Object.entries(value);
    for (const [k, v, isIdx] of entries) buildNode(childrenEl, k, v, depth + 1, isIdx);
  } else {
    const colon = document.createElement("span"); colon.className = "colon"; colon.textContent = ":";
    row.appendChild(colon);
    valEl = document.createElement("span");
    valEl.className = "val-" + t;
    valEl.textContent = t === "null" ? "null" : t === "string" ? JSON.stringify(value) : String(value);
    row.appendChild(valEl);
  }

  node.el.appendChild(row);
  if (childrenEl) node.el.appendChild(childrenEl);
  node.rowEl = row; node.keyEl = keyEl; node.valEl = valEl; node.childrenEl = childrenEl;
  node.keyText = isIndex ? key : key;
  node.ownText = key + " " + (branch ? preview(value) : (valEl ? valEl.textContent : ""));
  node.caret = caret;
  node.branch = branch;

  // 默认展开: 根对象与 data 数组（深度 0/1）
  if (branch) {
    const open = depth <= 1;
    node.childrenEl.classList.toggle("collapsed", !open);
    caret.textContent = open ? "▾" : "▸";
  }
  if (childrenEl) node._allNodes = null; // 惰性计算
  nodes.push(node);
  nodeByEl.set(node.el, node);
  parentElRoot(parentEl, node);
  return node;
}
function parentElRoot(parentEl, node){ parentEl.appendChild(node.el); }

function toggle(node, force){
  if (!node.branch) return;
  const collapsed = node.childrenEl.classList.contains("collapsed");
  const next = force === undefined ? collapsed : force;
  node.childrenEl.classList.toggle("collapsed", !next);
  node.caret.textContent = next ? "▾" : "▸";
}
function highlight(el, orig, q){
  if (!q) { el.textContent = orig; return; }
  const lower = orig.toLowerCase();
  let idx = lower.indexOf(q), out = "", last = 0;
  while (idx !== -1 && idx < orig.length) {
    out += escapeHtml(orig.slice(last, idx)) + "<mark>" + escapeHtml(orig.slice(idx, idx + q.length)) + "</mark>";
    last = idx + q.length;
    idx = lower.indexOf(q, last);
  }
  out += escapeHtml(orig.slice(last));
  el.innerHTML = out;
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}

function applySearchDeep(){
  const q = qInput.value.trim().toLowerCase();
  if (!q) {
    for (const node of nodes) {
      node.el.style.display = "";
      node.keyEl.textContent = node.keyText;
      if (node.valEl) node.valEl.textContent = node.valText;
      if (node.branch) toggle(node, node.depth <= 1);
    }
    hitsEl.textContent = "";
    return;
  }
  let count = 0;
  for (const node of nodes) {
    const hit = node._text.toLowerCase().includes(q);
    node.el.style.display = hit ? "" : "none";
    if (hit) {
      count++;
      highlight(node.keyEl, node.keyText, q);
      if (node.valEl) highlight(node.valEl, node.valText, q);
      if (node.branch) toggle(node, true);
    } else {
      node.keyEl.textContent = node.keyText;
      if (node.valEl) node.valEl.textContent = node.valText;
    }
  }
  hitsEl.textContent = `命中 ${count} 个节点`;
}

const rootNode = buildNode(tree, "$", DATA, 0, false);
rootNode.caret.textContent = "▾";
rootNode.childrenEl.classList.remove("collapsed");

// 预计算每个节点的子树文本，供搜索使用
(function initText(el){
  const node = nodeByEl.get(el);
  if (!node) return "";
  node.valText = node.valEl ? node.valEl.textContent : "";
  node.keyText = node.keyEl.textContent;
  let txt = node.keyText + " " + node.valText;
  if (node.childrenEl) {
    const parts = [];
    for (const child of node.childrenEl.children) parts.push(initText(child));
    txt += " " + parts.join(" ");
  }
  node._text = txt;
  return txt;
})(rootNode.el);

tree.addEventListener("click", (e) => {
  const row = e.target.closest(".row");
  if (!row) return;
  const node = nodeByEl.get(row.parentElement);
  if (node && node.branch) toggle(node);
});

document.getElementById("expand").addEventListener("click", () => { for (const n of nodes) if (n.branch) toggle(n, true); });
document.getElementById("collapse").addEventListener("click", () => { for (const n of nodes) if (n.branch) toggle(n, false); });
document.getElementById("reset").addEventListener("click", () => {
  qInput.value = "";
  for (const n of nodes) { if (n.branch) toggle(n, n.depth <= 1); n.el.style.display = ""; n.keyEl.textContent = n.keyText; if (n.valEl) n.valEl.textContent = n.valText ?? n.valEl.textContent; }
  hitsEl.textContent = "";
});
let timer = null;
qInput.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(applySearchDeep, 120); });
</script>
</body>
</html>
"""

size_kb = SRC.stat().st_size / 1024
html_doc = (
    HTML.replace("__DATA__", json.dumps(DATA, ensure_ascii=False))
    .replace("__SIZE__", f"{size_kb:.0f} KB")
    .replace("__RECORDS__", str(RECORDS))
    .replace("__TOTAL__", str(DATA.get("total", "")))
)
OUT.write_text(html_doc, encoding="utf-8")
print(f"written: {OUT} ({OUT.stat().st_size} bytes)")
