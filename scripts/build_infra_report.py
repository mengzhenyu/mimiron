# -*- coding: utf-8 -*-
"""根据 infra_stats.json 生成自包含 HTML 报告 (纯内联 SVG + 内联数据, 无外网依赖)."""
import html
import json
import math
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATS = ROOT / "output" / "infra_stats.json"
OUT = ROOT / "output" / "index.html"

COLORS = ["#2f6fed", "#f79009", "#12b76a", "#7a5af8", "#0ba5ec", "#98a2b3", "#e31b54"]


def esc(v):
    return html.escape("" if v is None else str(v))


def hbars(items, color="#2f6fed", width=680):
    """水平条形图 SVG"""
    items = [it for it in items]
    maxv = max((it["count"] for it in items), default=1)
    label_w, bar_max, row_h = 200, 360, 34
    height = len(items) * row_h + 16
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i, it in enumerate(items):
        y = 8 + i * row_h
        bw = 0 if maxv == 0 else it["count"] / maxv * bar_max
        parts.append(
            f'<text x="0" y="{y + 18}" font-size="12.5" fill="#344054">{esc(it["name"])}</text>'
            f'<rect x="{label_w}" y="{y + 5}" width="{bar_max}" height="20" rx="4" fill="#eef1f7"/>'
            f'<rect x="{label_w}" y="{y + 5}" width="{max(2, bw):.1f}" height="20" rx="4" fill="{color}"/>'
            f'<text x="{label_w + bar_max + 10}" y="{y + 20}" font-size="13" font-weight="600" fill="#101828">{it["count"]}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def vbars(items, color="#2f6fed", width=680, height=230):
    """垂直柱状图 SVG"""
    n = max(1, len(items))
    maxv = max((it["count"] for it in items), default=1)
    pad_l, pad_r, pad_t, pad_b = 30, 10, 20, 42
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    slot = plot_w / n
    bar_w = min(34, slot * 0.62)
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i, it in enumerate(items):
        bh = 0 if maxv == 0 else it["count"] / maxv * plot_h
        x = pad_l + i * slot + (slot - bar_w) / 2
        y = pad_t + plot_h - bh
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="3" fill="{color}"/>'
            f'<text x="{x + bar_w / 2:.1f}" y="{y - 5:.1f}" font-size="11.5" font-weight="600" text-anchor="middle" fill="#101828">{it["count"]}</text>'
            f'<text x="{x + bar_w / 2:.1f}" y="{height - 24}" font-size="11.5" text-anchor="middle" fill="#667085">{esc(it["name"])}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def donut_svg(items, size=210, r=78, inner=50):
    total = sum(it["count"] for it in items) or 1
    cx = cy = size / 2
    parts = [f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img">']
    start = -90.0
    for i, it in enumerate(items):
        sweep = it["count"] / total * 360.0
        end = start + sweep
        a1, a2 = math.radians(start), math.radians(end)
        x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
        x2, y2 = cx + r * math.cos(a2), cy + r * math.sin(a2)
        large = 1 if sweep > 180 else 0
        color = COLORS[i % len(COLORS)]
        parts.append(
            f'<path d="M {cx} {cy} L {x1:.2f} {y1:.2f} A {r} {r} 0 {large} 1 {x2:.2f} {y2:.2f} Z" '
            f'fill="{color}"/>'
        )
        start = end
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="{inner}" fill="#ffffff"/>')
    parts.append("</svg>")
    return "".join(parts)


def donut_legend(items, total):
    rows = []
    for i, it in enumerate(items):
        pct = it["count"] / total * 100 if total else 0
        rows.append(
            f'<div class="legend-row"><span class="dot" style="background:{COLORS[i % len(COLORS)]}"></span>'
            f'<span class="legend-name">{esc(it["name"])}</span>'
            f'<span class="legend-val">{it["count"]} · {pct:.1f}%</span></div>'
        )
    return "".join(rows)


def field_rows(fields):
    rows = []
    for f in fields:
        distinct = f.get("distinct", "—")
        rows.append(
            "<tr>"
            f'<td class="mono">{esc(f["field"])}</td>'
            f'<td>{esc(", ".join(f["types"].keys()))}</td>'
            f'<td>{f["present_rate"] * 100:.1f}%</td>'
            f'<td>{f["null_rate"] * 100:.1f}%</td>'
            f'<td>{distinct}</td>'
            f'<td class="mono sample">{esc(f["sample"])}</td>'
            "</tr>"
        )
        for c in f.get("children", []) or []:
            rows.append(
                "<tr class=\"child\">"
                f'<td class="mono">{esc(f["field"] + "." + c["field"])}</td>'
                f'<td>{esc(", ".join(c["types"].keys()))}</td>'
                f'<td>—</td>'
                f'<td>{c["null_rate"] * 100:.1f}%</td>'
                f'<td>{c["distinct"]}</td>'
                f'<td class="mono sample">{esc(c["sample"])}</td>'
                "</tr>"
            )
    return "".join(rows)


def build():
    s = json.loads(STATS.read_text(encoding="utf-8"))
    top = s["top_level"]
    dims = s["dimensions"]
    naming = s["naming"]
    quality = s["quality"]
    detail = s["detail"]
    total = top["total"] or top["records"]
    coverage = top["records"] / total * 100 if total else 0

    status_items = [{"name": f"status = {x['name']}", "count": x["count"]} for x in dims["status"]]
    vendor_items = dims["vendor"]
    model_items = dims["model"]
    column_items = naming["column"]
    rack_items = naming["rack_no"]
    side_items = naming["side"]
    uninit = quality["vendor_uninitialized"]
    uninit_pct = uninit / top["records"] * 100

    conclusions = [
        f"<b>分页并未取全：</b>本次响应仅返回 <b>{top['records']}</b> 条，而 total/serverTotal 均为 <b>{total}</b>，覆盖率约 <b>{coverage:.1f}%</b>；剩余 {total - top['records']} 条需翻页或在请求中调整 _start/_end 获取。",
        f"<b>数据质量偏低：</b>{quality['vendor_uninitialized']} 条（{uninit_pct:.0f}%）厂商为“未初始化”，{quality['model_uninitialized']} 条型号为“未初始化”，{quality['spec_null']} 条规格为空，且同样 96 条维保厂商为“未初始化”；仅 4 条 000-PWM1028MAN 批次信息完整。",
        "<b>status 与数据完善度完全重合：</b>status=0 的 4 条恰好是信息完整的“突破电气(天津)”设备，status=1 的 96 条恰好全部未初始化。二者强相关，但接口未返回状态字典，业务含义不能臆断。",
        f"<b>命名高度规范：</b>{naming['it_pattern_count']} 条严格符合 <span class='mono'>IT201-&lt;A-D&gt;&lt;02-14&gt;-PDU-&lt;A/B&gt;</span>；列分布 A/B/C/D = {column_items[0]['count']}/{column_items[1]['count']}/{column_items[2]['count']}/{column_items[3]['count']}，柜号 02–12 每个编号 8 台（横跨 4 列 × 2 侧），13 号 6 台，14 号仅 B 列 2 台。",
        "<b>无重复、无越界：</b>name 与 guid 均 100% 唯一；100 条记录的楼栋（1号楼）、房间（数据机房-IT201）、品类（三相交流rPDU）完全恒定，没有跨房间/跨品类异常记录。",
        f"<b>双路冗余清晰：</b>powerLine A/B 各 {side_items[0]['count']}/{side_items[1]['count']} 条，与命名侧别一致；规则命名的 96 台每柜 A/B 侧各 1 台，符合双路 PDU 冗余。4 条特殊批次 tag 均重复为 PWM1028MAN，且 2025-05-21 批量创建、2026-08-07 批量修改，明显是历史导入数据。",
    ]
    conclusions_html = "".join(f"<li>{c}</li>" for c in conclusions)

    field_table = field_rows(s["fields"])

    rows_json = json.dumps(detail, ensure_ascii=False)

    js = """
const ROWS = __ROWS__;
const state = { q: "", status: "all", vendor: "all", column: "all", sortKey: "name", sortDir: 1 };
const fmt = v => (v === null || v === undefined || v === "" ? "—" : String(v));
function cell(v, cls) { return `<td class="${cls || ""}">${escapeHtml(fmt(v))}</td>`; }
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function statusBadge(v){ const cls = v === 0 ? "badge amber" : v === 1 ? "badge blue" : "badge gray"; return `<span class="${cls}">${fmt(v)}</span>`; }
function render(){
  const q = state.q.toLowerCase();
  let list = ROWS.filter(r => {
    if (state.status !== "all" && String(r.status) !== state.status) return false;
    if (state.vendor !== "all" && r.vendor !== state.vendor) return false;
    if (state.column !== "all" && r.column !== state.column) return false;
    if (!q) return true;
    return Object.values(r).some(v => String(v ?? "").toLowerCase().includes(q));
  });
  const dir = state.sortDir;
  list.sort((a,b) => {
    let x = a[state.sortKey], y = b[state.sortKey];
    if (state.sortKey === "status") { x = Number(x); y = Number(y); }
    if (x === y) return 0;
    return (x > y ? 1 : -1) * dir;
  });
  document.getElementById("tbody").innerHTML = list.map((r, i) => `
    <tr>
      <td class="idx">${i + 1}</td>
      <td class="mono name">${escapeHtml(r.name)}</td>
      <td>${escapeHtml(r.column)}</td>
      <td>${escapeHtml(r.rackNo)}</td>
      <td>${escapeHtml(r.side)}</td>
      <td>${statusBadge(r.status)}</td>
      <td>${escapeHtml(fmt(r.vendor))}</td>
      <td>${escapeHtml(fmt(r.model))}</td>
      <td>${escapeHtml(fmt(r.spec))}</td>
      <td>${escapeHtml(fmt(r.powerLine))}</td>
      <td class="mono">${escapeHtml(fmt(r.tag))}</td>
      <td>${escapeHtml(fmt(r.category))}</td>
      <td>${escapeHtml(fmt(r.building))}</td>
      <td>${escapeHtml(fmt(r.room))}</td>
      <td class="mono guid">${escapeHtml(fmt(r.guid))}</td>
      <td class="mono">${escapeHtml(fmt(r.gmtCreate).replace("T"," ").replace(".000+00:00"," UTC"))}</td>
    </tr>`).join("");
  document.getElementById("count").textContent = `显示 ${list.length} / ${ROWS.length} 条（响应 data=${ROWS.length}，total=__TOTAL__）`;
}
function bind(){
  document.getElementById("q").addEventListener("input", e => { state.q = e.target.value; render(); });
  document.getElementById("status").addEventListener("change", e => { state.status = e.target.value; render(); });
  document.getElementById("vendor").addEventListener("change", e => { state.vendor = e.target.value; render(); });
  document.getElementById("column").addEventListener("change", e => { state.column = e.target.value; render(); });
  document.getElementById("reset").addEventListener("click", () => {
    state.q=""; state.status="all"; state.vendor="all"; state.column="all"; state.sortKey="name"; state.sortDir=1;
    document.getElementById("q").value=""; document.getElementById("status").value="all";
    document.getElementById("vendor").value="all"; document.getElementById("column").value="all";
    render();
  });
  document.querySelectorAll("th[data-key]").forEach(th => th.addEventListener("click", () => {
    const k = th.getAttribute("data-key");
    if (state.sortKey === k) state.sortDir *= -1; else { state.sortKey = k; state.sortDir = 1; }
    render();
  }));
}
bind(); render();
""".replace("__ROWS__", rows_json).replace("__TOTAL__", str(total))

    vendor_options = "".join(f'<option value="{esc(v["name"])}">{esc(v["name"])} ({v["count"]})</option>' for v in vendor_items)
    column_options = "".join(f'<option value="{esc(v["name"])}">{esc(v["name"])} ({v["count"]})</option>' for v in column_items)

    html_doc = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>观星系统 · 三相交流rPDU 基础设施数据报告</title>
<style>
:root{--bg:#f5f7fb;--card:#fff;--line:#e4e8f0;--text:#101828;--muted:#667085;--brand:#2f6fed;--warn:#f79009;--ok:#12b76a;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;line-height:1.65;font-size:14px}
.wrap{max-width:1240px;margin:0 auto;padding:28px 20px 60px}
.hero{background:linear-gradient(135deg,#1d3f8f,#2f6fed 55%,#4f8bff);color:#fff;border-radius:18px;padding:28px 30px;box-shadow:0 10px 30px rgba(47,111,237,.22)}
.hero h1{margin:0 0 6px;font-size:26px;letter-spacing:.5px}
.hero p{margin:0;opacity:.9;font-size:13px}
.hero .meta{margin-top:14px;display:flex;flex-wrap:wrap;gap:8px}
.chip{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.22);padding:4px 10px;border-radius:999px;font-size:12px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin:18px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 18px 14px}
.kpi .label{color:var(--muted);font-size:12px}
.kpi .value{font-size:28px;font-weight:700;margin:4px 0 0;letter-spacing:.3px}
.kpi .sub{color:var(--muted);font-size:12px;margin-top:2px}
.kpi.warn .value{color:var(--warn)}
.kpi.ok .value{color:var(--ok)}
section{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px 24px;margin-top:18px}
h2{font-size:18px;margin:0 0 14px;display:flex;align-items:center;gap:8px}
h2:before{content:"";width:4px;height:18px;border-radius:2px;background:var(--brand)}
h3{font-size:14px;margin:18px 0 8px;color:#344054}
ul.findings{margin:0;padding-left:20px}
ul.findings li{margin:9px 0}
.mono,.sample,.guid{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
pre.structure{background:#0f172a;color:#d7e0f2;border-radius:10px;padding:16px 18px;overflow:auto;font-size:12.5px;line-height:1.6}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{border-bottom:1px solid var(--line);padding:8px 9px;text-align:left;vertical-align:top}
th{background:#f8fafc;color:#475467;font-weight:600;position:sticky;top:0;z-index:1}
tr.child td:first-child{padding-left:24px;color:#475467}
td.sample{max-width:320px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:18px}
.chart-card{border:1px solid var(--line);border-radius:12px;padding:16px}
.chart-card h4{margin:0 0 12px;font-size:14px;color:#344054}
.donut-wrap{display:flex;align-items:center;gap:18px;flex-wrap:wrap}
.legend-row{display:flex;align-items:center;gap:8px;margin:8px 0;font-size:12.5px}
.dot{width:10px;height:10px;border-radius:50%;display:inline-block}
.legend-name{flex:1;color:#344054}
.legend-val{color:#101828;font-weight:600}
.table-tools{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
input[type=text],select{border:1px solid var(--line);border-radius:9px;padding:8px 11px;font-size:13px;background:#fff;color:var(--text);outline:none}
input[type=text]{min-width:260px}
input[type=text]:focus,select:focus{border-color:var(--brand);box-shadow:0 0 0 3px rgba(47,111,237,.12)}
button{border:1px solid var(--line);background:#fff;border-radius:9px;padding:8px 14px;font-size:13px;cursor:pointer;color:#344054}
button:hover{border-color:var(--brand);color:var(--brand)}
.count{color:var(--muted);font-size:12.5px;margin-left:auto}
.table-scroll{overflow:auto;max-height:620px;border:1px solid var(--line);border-radius:10px}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600}
.badge.blue{background:#eaf1ff;color:#2f6fed}
.badge.amber{background:#fff4e6;color:#b54708}
.badge.gray{background:#f2f4f7;color:#667085}
th[data-key]{cursor:pointer;user-select:none;white-space:nowrap}
th[data-key]:after{content:" ↕";color:#98a2b3;font-size:11px}
.footer{color:var(--muted);font-size:12px;margin-top:22px;text-align:center}
@media (max-width:720px){.hero{padding:22px 18px}.kpis{grid-template-columns:repeat(2,1fr)}section{padding:18px}input[type=text]{min-width:100%}}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <h1>三相交流rPDU 基础设施数据报告</h1>
    <p>观星系统 · 1号楼 / 数据机房-IT201 / categoryId=292（fullPath 1.130.144.292）</p>
    <div class="meta">
      <span class="chip">数据源：output/infra_64c413bd_room_dd48829c_292.json</span>
      <span class="chip">HTTP 200 · JSON</span>
      <span class="chip">生成时间：__GEN_TIME__</span>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi"><div class="label">响应记录数</div><div class="value">__RECORDS__</div><div class="sub">当前页 pageSize=100</div></div>
    <div class="kpi"><div class="label">总记录数 total</div><div class="value">__TOTAL__</div><div class="sub">serverTotal 同为 __TOTAL__</div></div>
    <div class="kpi warn"><div class="label">厂商/型号未初始化</div><div class="value">__UNINIT__</div><div class="sub">占本页 __UNINIT_PCT__%</div></div>
    <div class="kpi ok"><div class="label">命名规范覆盖率</div><div class="value">__NAMED__</div><div class="sub">符合 IT201-列-柜号-PDU-侧</div></div>
    <div class="kpi"><div class="label">维度恒定</div><div class="value">3</div><div class="sub">楼栋 / 房间 / 品类均唯一</div></div>
  </div>

  <section>
    <h2>关键发现</h2>
    <ul class="findings">__CONCLUSIONS__</ul>
  </section>

  <section>
    <h2>JSON 结构分析</h2>
    <h3>顶层结构</h3>
    <pre class="structure">{
  "data": [ { ...基础设施对象... }, ... 共 __RECORDS__ 条 ],
  "total": __TOTAL__,        // 分页总条数
  "serverTotal": __TOTAL__   // 服务端总条数（与 total 一致）
}
// 顶层为对象（非数组）；分页字段为 total / serverTotal；
// 本页取 100 条，等价于 _start=0 &amp; _end=100，剩余 __REMAIN__ 条未取。</pre>

    <h3>字段清单（出现率 / 空值率 / 区分度）</h3>
    <div class="table-scroll" style="max-height:none">
      <table>
        <thead><tr><th>字段</th><th>类型</th><th>出现率</th><th>空值率</th><th>区分度</th><th>示例值</th></tr></thead>
        <tbody>__FIELD_ROWS__</tbody>
      </table>
    </div>
    <h3>嵌套对象说明</h3>
    <div class="table-scroll" style="max-height:none">
      <table>
        <thead><tr><th>嵌套对象</th><th>包含字段</th><th>说明</th></tr></thead>
        <tbody>
          <tr><td class="mono">buildingGuid</td><td class="mono">guid, name</td><td>楼栋引用对象，100% 恒定为「1号楼」</td></tr>
          <tr><td class="mono">roomGuid</td><td class="mono">guid, name</td><td>房间引用对象，100% 恒定为「数据机房-IT201」</td></tr>
          <tr><td class="mono">vendorId</td><td class="mono">id, name</td><td>厂商引用；96 条为「未初始化」，4 条为「突破电气(天津)有限公司」</td></tr>
          <tr><td class="mono">modelId</td><td class="mono">id, name</td><td>型号引用；96 条为「未初始化」，4 条为 T10AAA1-16D1200C0720BCS01-1QD</td></tr>
          <tr><td class="mono">specId</td><td class="mono">id, name</td><td>规格引用；仅 4 条存在，其余为 null</td></tr>
          <tr><td class="mono">categoryId</td><td class="mono">id, name, fullPath</td><td>品类引用，100% 恒定为 292 / 三相交流rPDU / 1.130.144.292</td></tr>
          <tr><td class="mono">creatorId</td><td class="mono">id, loginName, name</td><td>创建人；96 条为 Admin，4 条为「本机手册Agent」</td></tr>
          <tr><td class="mono">modifiedId</td><td class="mono">id, loginName, name</td><td>修改人；92 条为 null，8 条有值</td></tr>
          <tr><td class="mono">maintenanceVendorId</td><td class="mono">id, name</td><td>维保厂商；96 条为「未初始化」，4 条无该字段</td></tr>
        </tbody>
      </table>
    </div>
    <h3>可用于分析的维度</h3>
    <div class="table-scroll" style="max-height:none">
      <table>
        <thead><tr><th>维度</th><th>取值情况</th><th>是否有区分度</th></tr></thead>
        <tbody>
          <tr><td class="mono">status</td><td>1=96，0=4（共 2 种）</td><td>有（且与厂商/型号完善度完全重合）</td></tr>
          <tr><td class="mono">vendorId.name</td><td>未初始化 96，突破电气 4</td><td>有</td></tr>
          <tr><td class="mono">modelId.name</td><td>未初始化 96，单一型号 4</td><td>有</td></tr>
          <tr><td class="mono">specId.name</td><td>null 96，三相PDU-16A-250V 4</td><td>有</td></tr>
          <tr><td class="mono">name（前缀）</td><td>IT201-列-柜号-PDU-侧 96，000-PWM1028MAN 4</td><td>有（可提取列/柜号/侧）</td></tr>
          <tr><td class="mono">powerLine / 命名侧别</td><td>A=50，B=50</td><td>有（双路对称）</td></tr>
          <tr><td class="mono">tag</td><td>97 个不同值（PWM1028MAN 重复 4 次）</td><td>有（近似唯一资产标签）</td></tr>
          <tr><td class="mono">buildingGuid / roomGuid / categoryId</td><td>各只有 1 个值</td><td>无（恒定，仅用于范围校验）</td></tr>
        </tbody>
      </table>
    </div>
  </section>

  <section>
    <h2>可视化图表</h2>
    <div class="grid2">
      <div class="chart-card">
        <h4>状态分布（status）</h4>
        <div class="donut-wrap">__STATUS_DONUT__<div>__STATUS_LEGEND__</div></div>
      </div>
      <div class="chart-card">
        <h4>厂商分布（vendorId.name）</h4>
        __VENDOR_BARS__
      </div>
      <div class="chart-card">
        <h4>型号分布（modelId.name）</h4>
        __MODEL_BARS__
      </div>
      <div class="chart-card">
        <h4>机柜列分布（A/B/C/D，96 台规则命名）</h4>
        __COLUMN_BARS__
      </div>
      <div class="chart-card">
        <h4>机柜编号分布（02–14，含 4 列 × 2 侧）</h4>
        __RACK_BARS__
      </div>
      <div class="chart-card">
        <h4>双路侧别分布（powerLine / 命名侧）</h4>
        __SIDE_BARS__
      </div>
    </div>
  </section>

  <section>
    <h2>明细表（100 条，可搜索/筛选/排序）</h2>
    <div class="table-tools">
      <input type="text" id="q" placeholder="搜索名称 / guid / tag / 厂商 / 型号…">
      <select id="status"><option value="all">全部状态</option><option value="1">status = 1 (96)</option><option value="0">status = 0 (4)</option></select>
      <select id="vendor"><option value="all">全部厂商</option>__VENDOR_OPTIONS__</select>
      <select id="column"><option value="all">全部机柜列</option>__COLUMN_OPTIONS__</select>
      <button id="reset">重置</button>
      <span class="count" id="count"></span>
    </div>
    <div class="table-scroll">
      <table>
        <thead><tr>
          <th>#</th><th data-key="name">名称</th><th data-key="column">列</th><th data-key="rackNo">柜号</th><th data-key="side">侧</th>
          <th data-key="status">状态</th><th data-key="vendor">厂商</th><th data-key="model">型号</th><th data-key="spec">规格</th>
          <th data-key="powerLine">回路</th><th data-key="tag">tag</th><th data-key="category">品类</th>
          <th data-key="building">楼栋</th><th data-key="room">房间</th><th data-key="guid">guid</th><th data-key="gmtCreate">创建时间</th>
        </tr></thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
  </section>

  <div class="footer">数据来源：观星系统 /r/equipment-list（后端映射 /infra/mi/{buildingGuid}/infra）· 本报告离线自包含，无外部依赖</div>
</div>
<script>__JS__</script>
</body>
</html>"""

    replacements = {
        "__GEN_TIME__": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "__RECORDS__": str(top["records"]),
        "__TOTAL__": str(total),
        "__REMAIN__": str(total - top["records"]),
        "__UNINIT__": str(uninit),
        "__UNINIT_PCT__": f"{uninit_pct:.0f}",
        "__NAMED__": f"{naming['it_pattern_count']} / {top['records']}",
        "__CONCLUSIONS__": conclusions_html,
        "__FIELD_ROWS__": field_table,
        "__STATUS_DONUT__": donut_svg(status_items),
        "__STATUS_LEGEND__": donut_legend(status_items, top["records"]),
        "__VENDOR_BARS__": hbars(vendor_items),
        "__MODEL_BARS__": hbars(model_items, "#7a5af8"),
        "__COLUMN_BARS__": hbars(column_items, "#12b76a"),
        "__RACK_BARS__": vbars(rack_items, "#0ba5ec"),
        "__SIDE_BARS__": hbars(side_items, "#2f6fed"),
        "__VENDOR_OPTIONS__": vendor_options,
        "__COLUMN_OPTIONS__": column_options,
        "__JS__": js,
    }
    for k, v in replacements.items():
        html_doc = html_doc.replace(k, v)

    OUT.write_text(html_doc, encoding="utf-8")
    print(f"written: {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    build()
