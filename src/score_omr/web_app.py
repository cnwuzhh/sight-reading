"""Lightweight local FastAPI web interface for human review, boundary editing, and piece reprocessing."""

from __future__ import annotations

import html
import json
import shutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from .config import Config
from .environment import inspect_environment
from .pipeline import OMRPipeline


class ManifestUpdate(BaseModel):
    manifest: dict[str, Any]


class RetryRequest(BaseModel):
    piece_id: str


def create_app(project_dir: str | Path = ".", config_path: str | None = None) -> FastAPI:
    app = FastAPI(title="Score OMR Local Review Studio", version="0.1.0")
    proj = Path(project_dir).resolve()
    input_dir = proj / "input"
    output_dir = proj / "output"
    work_dir = proj / "work"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    def _load_cfg() -> Config:
        return Config.load(config_path=config_path)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>Score OMR 人工复核与边界编辑工作台</title>
<style>
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 0; background: #f6f7f9; color: #222; }
header { background: #1f2937; color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; }
main { max-width: 1280px; margin: 20px auto; padding: 0 20px; }
.card { background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 16px; margin-bottom: 16px; }
.row { display: flex; gap: 16px; flex-wrap: wrap; }
.col { flex: 1; min-width: 320px; }
button { background: #2563eb; color: #fff; border: none; padding: 8px 14px; border-radius: 6px; cursor: pointer; margin-right: 8px; }
button.sec { background: #4b5563; }
button:hover { opacity: 0.92; }
textarea { width: 100%; min-height: 220px; font-family: monospace; font-size: 13px; border: 1px solid #d1d5db; border-radius: 6px; padding: 8px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border: 1px solid #e5e7eb; padding: 8px; text-align: left; }
th { background: #f9fafb; }
img.preview { max-width: 100%; border: 1px solid #d1d5db; border-radius: 4px; }
.badge { padding: 2px 8px; border-radius: 4px; color: #fff; font-size: 12px; font-weight: 600; }
.PASS { background: #16a34a; } .REVIEW { background: #d97706; } .FAIL { background: #dc2626; } .BLOCKED { background: #6b7280; }
</style>
</head>
<body>
<header>
  <div><b>Score OMR</b> — 本地五线谱识别与人工复核工作台</div>
  <div><a href="/api/download/all" style="color:#93c5fd;">下载全部结果 (ZIP)</a></div>
</header>
<main>
  <div class="card">
    <h3>1. 批量上传图片或 PDF 并运行分析 / 识别</h3>
    <input type="file" id="files" multiple accept=".jpg,.jpeg,.png,.tif,.tiff,.bmp,.webp,.pdf"/>
    <button onclick="uploadFiles()">上传文件</button>
    <button class="sec" onclick="runAnalyze()">仅分析曲目边界</button>
    <button onclick="runRecognize()">执行完整识别</button>
    <span id="statusMsg" style="margin-left:12px;color:#374151;"></span>
  </div>

  <div class="row">
    <div class="col card">
      <h3>2. 曲目边界与页面顺序 (manifest.json)</h3>
      <p style="font-size:13px;color:#555;">可直接调整 pages 顺序、新增/删除/合并/拆分 pieces、标记 is_example 或 ignore，保存后可单独重跑指定曲目。</p>
      <textarea id="manifestBox"></textarea>
      <div style="margin-top:8px;">
        <button onclick="loadManifest()">刷新 Manifest</button>
        <button onclick="saveManifest()">保存边界修改</button>
      </div>
    </div>
    <div class="col card">
      <h3>3. 识别结果与复核状态</h3>
      <button class="sec" onclick="loadSummary()">刷新列表</button>
      <div id="summaryBox" style="margin-top:10px;"></div>
    </div>
  </div>

  <div class="card">
    <h3>4. 原谱与识别谱对照 / 验证报告 / 单曲重跑</h3>
    <div id="detailBox">点击上方列表中的曲目查看对照图、声部与小节验证详情。</div>
  </div>
</main>
<script>
async function uploadFiles() {
  const inp = document.getElementById('files');
  if (!inp.files.length) return;
  const fd = new FormData();
  for (const f of inp.files) fd.append('files', f);
  setMsg('上传中...');
  const r = await fetch('/api/upload', { method: 'POST', body: fd });
  const j = await r.json();
  setMsg('已上传 ' + j.uploaded.length + ' 个文件');
}
async function runAnalyze() {
  setMsg('正在分析版面与曲目边界...');
  const r = await fetch('/api/analyze', { method: 'POST' });
  const j = await r.json();
  setMsg('分析完成，检出 ' + j.pieces.length + ' 个候选曲目/示例');
  await loadManifest();
}
async function runRecognize() {
  setMsg('正在运行完整 OMR 识别、验证与渲染（可能需要数十秒）...');
  const r = await fetch('/api/recognize', { method: 'POST' });
  const j = await r.json();
  setMsg('识别完成，共 ' + j.piece_count + ' 首');
  await loadManifest();
  await loadSummary();
}
async function loadManifest() {
  const r = await fetch('/api/manifest');
  if (!r.ok) { document.getElementById('manifestBox').value = '// 尚未生成 manifest.json'; return; }
  const j = await r.json();
  document.getElementById('manifestBox').value = JSON.stringify(j, null, 2);
}
async function saveManifest() {
  try {
    const parsed = JSON.parse(document.getElementById('manifestBox').value);
    const r = await fetch('/api/manifest', {
      method: 'PUT',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ manifest: parsed })
    });
    if (r.ok) setMsg('Manifest 已保存');
  } catch (e) { setMsg('JSON 格式错误: ' + e); }
}
async function loadSummary() {
  const r = await fetch('/api/summary');
  if (!r.ok) { document.getElementById('summaryBox').innerHTML = '暂无汇总结果。'; return; }
  const j = await r.json();
  let rows = '<table><tr><th>ID</th><th>曲名</th><th>状态</th><th>小节</th><th>时值通过</th><th>操作</th></tr>';
  for (const p of j.pieces || []) {
    rows += `<tr><td>${p.piece_id}</td><td>${p.title}</td><td><span class="badge ${p.status}">${p.status}</span></td><td>${p.measures}</td><td>${(p.duration_pass_ratio*100).toFixed(1)}%</td>`
      + `<td><button class="sec" onclick="viewPiece('${p.piece_id}')">对照</button>`
      + `<button onclick="retryPiece('${p.piece_id}')">重跑</button>`
      + `<a href="/api/piece/${p.piece_id}/download/musicxml" style="margin-left:6px;">XML</a></td></tr>`;
  }
  rows += '</table>';
  document.getElementById('summaryBox').innerHTML = rows;
}
async function viewPiece(pid) {
  const r = await fetch('/api/piece/' + pid);
  if (!r.ok) return;
  const j = await r.json();
  let html = `<h4>${j.metadata.piece.title} (${j.metadata.status})</h4>`;
  html += `<p>来源页码: ${j.metadata.piece.source_pages.map(x=>x+1).join(', ')} | 候选选择: ${j.metadata.candidate_selection_reason}</p>`;
  html += `<p><a href="/api/piece/${pid}/download/musicxml">下载 MusicXML</a> | <a href="/api/piece/${pid}/download/pdf">下载 PDF</a> | <a href="/api/piece/${pid}/download/midi">下载 MIDI</a> | <a href="/api/piece/${pid}/report" target="_blank">打开完整 HTML 报告</a></p>`;
  if (j.has_side_by_side) {
    html += `<img class="preview" src="/api/piece/${pid}/comparison" alt="Side by side comparison"/>`;
  }
  html += `<pre style="max-height:260px;overflow:auto;background:#f9fafb;padding:10px;border:1px solid #e5e7eb;">${JSON.stringify(j.validation.score_validation.metrics, null, 2)}</pre>`;
  document.getElementById('detailBox').innerHTML = html;
}
async function retryPiece(pid) {
  setMsg('正在重新处理曲目 ' + pid + ' ...');
  const r = await fetch('/api/retry', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ piece_id: pid })
  });
  if (r.ok) { setMsg('曲目 ' + pid + ' 重新处理完成'); await loadSummary(); await viewPiece(pid); }
}
function setMsg(t) { document.getElementById('statusMsg').textContent = t; }
loadManifest();
loadSummary();
</script>
</body>
</html>"""

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return inspect_environment(_load_cfg())

    @app.post("/api/upload")
    async def upload(files: list[UploadFile] = File(...)) -> dict[str, Any]:
        saved: list[str] = []
        for uf in files:
            safe_name = Path(uf.filename or "upload.png").name
            dst = input_dir / safe_name
            with dst.open("wb") as f:
                shutil.copyfileobj(uf.file, f)
            saved.append(safe_name)
        return {"uploaded": saved}

    @app.post("/api/analyze")
    def analyze() -> dict[str, Any]:
        pipe = OMRPipeline(_load_cfg(), work_dir=work_dir)
        return pipe.analyze_only(input_dir, output_dir)

    @app.post("/api/recognize")
    def recognize() -> dict[str, Any]:
        pipe = OMRPipeline(_load_cfg(), work_dir=work_dir)
        mpath = output_dir / "manifest.json"
        return pipe.run(input_dir, output_dir, manifest_path=mpath if mpath.exists() else None)

    @app.get("/api/manifest")
    def get_manifest() -> JSONResponse:
        mpath = output_dir / "manifest.json"
        if not mpath.exists():
            raise HTTPException(status_code=404, detail="manifest.json not found")
        return JSONResponse(json.loads(mpath.read_text(encoding="utf-8")))

    @app.put("/api/manifest")
    def put_manifest(body: ManifestUpdate) -> dict[str, str]:
        mpath = output_dir / "manifest.json"
        tmp = mpath.with_suffix(".tmp.json")
        tmp.write_text(json.dumps(body.manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(mpath)
        return {"status": "saved"}

    @app.get("/api/summary")
    def get_summary() -> JSONResponse:
        spath = output_dir / "summary.json"
        if not spath.exists():
            raise HTTPException(status_code=404, detail="summary.json not found")
        return JSONResponse(json.loads(spath.read_text(encoding="utf-8")))

    def _find_piece_dir(piece_id: str) -> Path:
        spath = output_dir / "summary.json"
        if spath.exists():
            data = json.loads(spath.read_text(encoding="utf-8"))
            for row in data.get("pieces", []):
                if str(row.get("piece_id")) == str(piece_id):
                    p = Path(row["output_dir"])
                    if p.exists():
                        return p
        raise HTTPException(status_code=404, detail=f"Piece {piece_id} not found")

    @app.get("/api/piece/{piece_id}")
    def get_piece(piece_id: str) -> dict[str, Any]:
        pdir = _find_piece_dir(piece_id)
        meta = json.loads((pdir / "metadata.json").read_text(encoding="utf-8"))
        val = json.loads((pdir / "validation.json").read_text(encoding="utf-8"))
        sbs = pdir / "comparison" / "side_by_side.png"
        return {"metadata": meta, "validation": val, "has_side_by_side": sbs.exists()}

    @app.get("/api/piece/{piece_id}/comparison")
    def get_piece_comparison(piece_id: str) -> FileResponse:
        pdir = _find_piece_dir(piece_id)
        sbs = pdir / "comparison" / "side_by_side.png"
        if not sbs.exists():
            raise HTTPException(status_code=404, detail="Comparison image not found")
        return FileResponse(sbs)

    @app.get("/api/piece/{piece_id}/report")
    def get_piece_report(piece_id: str) -> FileResponse:
        pdir = _find_piece_dir(piece_id)
        rep = pdir / "report.html"
        if not rep.exists():
            raise HTTPException(status_code=404, detail="Report not found")
        return FileResponse(rep)

    @app.get("/api/piece/{piece_id}/download/{kind}")
    def download_piece_file(piece_id: str, kind: str) -> FileResponse:
        pdir = _find_piece_dir(piece_id)
        ext_map = {"musicxml": "*.musicxml", "mxl": "*.mxl", "pdf": "*.pdf", "midi": "*.mid", "mscz": "*.mscz"}
        pattern = ext_map.get(kind)
        if not pattern:
            raise HTTPException(status_code=400, detail="Unsupported download kind")
        matches = list(pdir.glob(pattern))
        if not matches:
            raise HTTPException(status_code=404, detail=f"{kind} file not generated")
        return FileResponse(matches[0], filename=matches[0].name)

    @app.post("/api/retry")
    def retry_piece(req: RetryRequest) -> dict[str, Any]:
        cfg = Config.load(config_path=config_path, cli_overrides={"performance": {"cache": False}})
        pipe = OMRPipeline(cfg, work_dir=work_dir)
        mpath = output_dir / "manifest.json"
        return pipe.run(
            input_dir,
            output_dir,
            manifest_path=mpath if mpath.exists() else None,
            only_piece_id=req.piece_id,
        )

    @app.get("/api/download/all")
    def download_all() -> FileResponse:
        z = output_dir / "all_scores.zip"
        if not z.exists():
            raise HTTPException(status_code=404, detail="all_scores.zip not found")
        return FileResponse(z, filename="all_scores.zip")

    return app
