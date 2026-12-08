"""Browser-side Plotly PNG/PDF download — no image bytes through Reflex state."""

from __future__ import annotations

import json

# Plotly.toImage runs in the page. 3D PDF is a JPEG wrapped in a one-page PDF
# because plotly.js cannot export gl3d to PDF. 2D (dendrogram) uses native PDF.
DSS_EXPORT_PLOTLY_JS = r"""
window.dssExportPlotly = async function (rootId, fmt, stem, legendSections) {
  const root = document.getElementById(rootId);
  const gd = (root || document).querySelector('.js-plotly-plot, .plotly-graph-div');
  if (!gd || typeof Plotly === 'undefined' || typeof Plotly.toImage !== 'function') {
    console.error('Plot export: plot is not ready.');
    return;
  }
  const wantPdf = String(fmt).toLowerCase() === 'pdf';
  // Prefer the figure's declared layout size over a short client box (dendrogram
  // scrolls horizontally and clientHeight can be much smaller than layout.height).
  const layoutW = Number((gd.layout && gd.layout.width) || 0);
  const layoutH = Number((gd.layout && gd.layout.height) || 0);
  const fullW = Number((gd._fullLayout && gd._fullLayout.width) || 0);
  const fullH = Number((gd._fullLayout && gd._fullLayout.height) || 0);
  const width = Math.max(
    Math.round(layoutW || fullW || gd.clientWidth || 1200),
    400
  );
  let height = Math.max(
    Math.round(layoutH || fullH || gd.clientHeight || 800),
    300
  );
  const legend = Array.isArray(legendSections) ? legendSections : [];
  const stamp = (() => {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return (
      `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_` +
      `${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`
    );
  })();
  const filename = `${stem}_${stamp}.${wantPdf ? 'pdf' : 'png'}`;
  const is3d = !!(gd._fullLayout && gd._fullLayout.scene);

  const pageIsDark = () => {
    const html = document.documentElement;
    const radix = document.querySelector('.radix-themes');
    const themed = radix || html;
    if (themed.classList.contains('light')) return false;
    if (themed.classList.contains('dark')) return true;
    const theme = html.getAttribute('data-theme') || html.getAttribute('data-appearance') || '';
    if (theme === 'light') return false;
    if (theme === 'dark') return true;
    let node = gd;
    while (node && node !== document.documentElement) {
      const bg = getComputedStyle(node).backgroundColor || '';
      const m = bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([.\d]+))?/);
      if (m && (m[4] === undefined || Number(m[4]) > 0.05)) {
        const lum = 0.2126 * +m[1] + 0.7152 * +m[2] + 0.0722 * +m[3];
        return lum < 140;
      }
      node = node.parentElement;
    }
    return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  };

  const resolvedMargin = () => {
    // Live dendrogram autosize often stores effective margins only on _fullLayout.
    const raw = (gd.layout && gd.layout.margin) || {};
    const full = (gd._fullLayout && gd._fullLayout.margin) || {};
    const pick = (key, fallback) => {
      const a = Number(raw[key]);
      if (Number.isFinite(a)) return a;
      const b = Number(full[key]);
      if (Number.isFinite(b)) return b;
      return fallback;
    };
    return {
      l: pick('l', 0),
      r: pick('r', 0),
      t: pick('t', 30),
      b: pick('b', 0),
    };
  };

  const applyPlotDomain = (fig, w, h) => {
    // Keep the plot/scene inside the margin box so baked legend annotations
    // in the bottom band cannot sit on top of the graphic (esp. gl3d).
    const m = fig.layout.margin || {};
    const l = Number(m.l) || 0;
    const r = Number(m.r) || 0;
    const t = Number(m.t) || 0;
    const b = Number(m.b) || 0;
    const x0 = Math.min(0.95, Math.max(0, l / w));
    const x1 = Math.max(x0 + 0.02, Math.min(1, 1 - r / w));
    const y0 = Math.min(0.95, Math.max(0, b / h));
    const y1 = Math.max(y0 + 0.02, Math.min(1, 1 - t / h));
    const domain = { x: [x0, x1], y: [y0, y1] };
    if (fig.layout.scene) {
      fig.layout.scene = Object.assign({}, fig.layout.scene, { domain: domain });
    } else {
      fig.layout.xaxis = Object.assign({}, fig.layout.xaxis || {}, { domain: domain.x });
      fig.layout.yaxis = Object.assign({}, fig.layout.yaxis || {}, { domain: domain.y });
    }
  };

  const themedFigure = () => {
    const layout = JSON.parse(JSON.stringify(gd.layout || {}));
    layout.margin = resolvedMargin();
    if (is3d && gd._fullLayout && gd._fullLayout.scene && gd._fullLayout.scene.camera) {
      layout.scene = layout.scene || {};
      layout.scene.camera = JSON.parse(JSON.stringify(gd._fullLayout.scene.camera));
    }
    // Dendrogram C-labels live as HTML overlays; bake them for export.
    if (root) {
      const raw = root.getAttribute('data-dss-clabel-anns');
      if (raw) {
        try {
          const extra = JSON.parse(raw);
          if (Array.isArray(extra) && extra.length) {
            layout.annotations = (layout.annotations || []).concat(extra);
          }
        } catch (err) {
          console.warn('Plot export: could not parse C-label annotations', err);
        }
      }
    }
    const dark = pageIsDark();
    const paper = dark ? '#111113' : '#ffffff';
    const ink = dark ? '#e4e4e7' : '#1f1f1f';
    const grid = dark ? '#3f3f46' : '#e4e4e7';
    layout.paper_bgcolor = paper;
    layout.plot_bgcolor = paper;
    layout.font = Object.assign({}, layout.font || {}, { color: ink });
    layout.autosize = false;
    layout.width = width;
    layout.height = height;
    const patchAxis = (axis) => {
      if (!axis || typeof axis !== 'object') return;
      axis.gridcolor = grid;
      axis.zerolinecolor = grid;
      axis.linecolor = ink;
      axis.tickfont = Object.assign({}, axis.tickfont || {}, { color: ink });
      if (axis.title && typeof axis.title === 'object') {
        axis.title.font = Object.assign({}, axis.title.font || {}, { color: ink });
      }
      axis.color = ink;
    };
    patchAxis(layout.xaxis);
    patchAxis(layout.yaxis);
    if (layout.scene) {
      layout.scene.bgcolor = paper;
      ['xaxis', 'yaxis', 'zaxis'].forEach((key) => {
        layout.scene[key] = layout.scene[key] || {};
        patchAxis(layout.scene[key]);
        layout.scene[key].backgroundcolor = paper;
        layout.scene[key].showbackground = true;
      });
    }
    return { data: gd.data, layout: layout };
  };

  const downloadUrl = (url, name, revoke) => {
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    if (revoke) {
      setTimeout(() => URL.revokeObjectURL(url), 1500);
    }
  };

  const jpegToPdfObjectUrl = (jpegBytes, imgW, imgH) => {
    const encoder = new TextEncoder();
    const chunks = [];
    const offsets = [0];
    let pos = 0;
    const addText = (text) => {
      const part = encoder.encode(text);
      chunks.push(part);
      pos += part.length;
    };
    const addBytes = (bytes) => {
      chunks.push(bytes);
      pos += bytes.length;
    };
    const maxSide = 792;
    const scale = Math.min(1, maxSide / Math.max(imgW, imgH));
    const pageW = Math.max(1, Math.round(imgW * scale));
    const pageH = Math.max(1, Math.round(imgH * scale));
    addText('%PDF-1.4\n');
    offsets[1] = pos;
    addText('1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n');
    offsets[2] = pos;
    addText('2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n');
    offsets[3] = pos;
    addText(
      `3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pageW} ${pageH}] ` +
        `/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >> endobj\n`
    );
    offsets[4] = pos;
    addText(
      `4 0 obj << /Type /XObject /Subtype /Image /Width ${imgW} /Height ${imgH} ` +
        `/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode ` +
        `/Length ${jpegBytes.length} >> stream\n`
    );
    addBytes(jpegBytes);
    addText('\nendstream endobj\n');
    offsets[5] = pos;
    const content = `q ${pageW} 0 0 ${pageH} 0 0 cm /Im0 Do Q\n`;
    addText(`5 0 obj << /Length ${content.length} >> stream\n${content}endstream endobj\n`);
    const xrefPos = pos;
    addText('xref\n0 6\n0000000000 65535 f \n');
    for (let i = 1; i <= 5; i++) {
      addText(`${String(offsets[i]).padStart(10, '0')} 00000 n \n`);
    }
    addText(`trailer << /Size 6 /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF`);
    const total = chunks.reduce((n, c) => n + c.length, 0);
    const out = new Uint8Array(total);
    let o = 0;
    for (const c of chunks) {
      out.set(c, o);
      o += c.length;
    }
    return URL.createObjectURL(new Blob([out], { type: 'application/pdf' }));
  };

  const bakeLegend = (fig, ink) => {
    if (!legend.length) return height;
    const fontPx = 12;
    const lineH = fontPx * 1.35;
    const markerR = 5;
    const left = 16;
    const colGap = 28;
    const cols = Math.max(1, Math.min(4, Math.floor(width / 220)));
    const colW = (width - left * 2 - colGap * (cols - 1)) / cols;
    let legendH = 18;
    legend.forEach((section) => {
      legendH += lineH + 4;
      const entries = section.entries || [];
      for (let i = 0; i < entries.length; i += cols) legendH += lineH + 2;
      legendH += 8;
    });
    legendH = Math.max(48, legendH);
    const gap = 28;
    // Grow the canvas and bottom margin so the legend sits under the plot
    // (and under dendrogram leaf labels), not inside the existing margin.b.
    const oldB = Number((fig.layout.margin || {}).b) || 0;
    const totalH = height + legendH + gap;
    const legendBand = legendH + gap;
    const anns = Array.isArray(fig.layout.annotations)
      ? fig.layout.annotations.slice()
      : [];
    const shapes = Array.isArray(fig.layout.shapes)
      ? fig.layout.shapes.slice()
      : [];
    // Paper y=0 is the bottom of the figure; keep legend inside the new band.
    const yPaper = (pxFromBottom) => pxFromBottom / totalH;
    const addText = (x, yFromBottom, text, bold) => {
      anns.push({
        xref: 'paper',
        yref: 'paper',
        x: x / width,
        y: yPaper(yFromBottom),
        xanchor: 'left',
        yanchor: 'bottom',
        showarrow: false,
        text: bold ? '<b>' + String(text) + '</b>' : String(text),
        font: { size: fontPx, color: ink, family: 'Arial, sans-serif' },
      });
    };
    const addMarker = (x, yFromBottom, entry) => {
      if (!entry.color || entry.symbol === 'none') return;
      if (entry.symbol === 'line') {
        shapes.push({
          type: 'line',
          xref: 'paper',
          yref: 'paper',
          x0: (x - 8) / width,
          x1: (x + 8) / width,
          y0: yPaper(yFromBottom),
          y1: yPaper(yFromBottom),
          line: {
            color: entry.color,
            width: 2,
            dash: entry.dash ? 'dash' : 'solid',
          },
        });
        return;
      }
      shapes.push({
        type: 'circle',
        xref: 'paper',
        yref: 'paper',
        x0: (x - markerR) / width,
        x1: (x + markerR) / width,
        y0: yPaper(yFromBottom - markerR),
        y1: yPaper(yFromBottom + markerR),
        fillcolor: entry.color,
        line: { color: ink, width: 0.6 },
      });
    };
    // yanchor is bottom, so text grows upward — start lower in the band.
    let y = legendH - 20;
    legend.forEach((section) => {
      addText(left, y, section.title || 'Legend', true);
      y -= lineH + 4;
      const entries = section.entries || [];
      for (let i = 0; i < entries.length; i += cols) {
        const row = entries.slice(i, i + cols);
        row.forEach((entry, col) => {
          const x0 = left + col * (colW + colGap);
          addMarker(x0 + 8, y + fontPx * 0.35, entry);
          const count = entry.count > 0 ? ' (' + entry.count + ')' : '';
          addText(x0 + 22, y, (entry.name || '') + count, false);
        });
        y -= lineH + 2;
      }
      y -= 8;
    });
    fig.layout.annotations = anns;
    fig.layout.shapes = shapes;
    fig.layout.autosize = false;
    fig.layout.width = width;
    fig.layout.height = totalH;
    const margin = Object.assign({}, fig.layout.margin || {});
    // Preserve original bottom chrome (leaf labels, etc.) above the legend band.
    margin.b = oldB + legendBand;
    fig.layout.margin = margin;
    applyPlotDomain(fig, width, totalH);
    return totalH;
  };

  try {
    const fig = themedFigure();
    const dark = pageIsDark();
    const ink = dark ? '#e4e4e7' : '#1f1f1f';
    height = bakeLegend(fig, ink);
    if (!wantPdf) {
      const url = await Plotly.toImage(fig, {
        format: 'png',
        width: width,
        height: height,
        scale: 2,
      });
      downloadUrl(url, filename, false);
      return;
    }
    if (!is3d) {
      const url = await Plotly.toImage(fig, {
        format: 'pdf',
        width: width,
        height: height,
      });
      downloadUrl(url, filename, false);
      return;
    }
    const jpegUrl = await Plotly.toImage(fig, {
      format: 'jpeg',
      width: width,
      height: height,
      scale: 2,
    });
    const raw = atob(jpegUrl.split(',')[1]);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) {
      bytes[i] = raw.charCodeAt(i);
    }
    const imgW = Math.round(width * 2);
    const imgH = Math.round(height * 2);
    const pdfUrl = jpegToPdfObjectUrl(bytes, imgW, imgH);
    downloadUrl(pdfUrl, filename, true);
  } catch (err) {
    console.error('Plot export failed', err);
  }
};
"""


def export_plot_script(
    root_id: str,
    fmt: str,
    stem: str,
    legend: list | None = None,
) -> str:
    """JS that downloads one on-screen Plotly figure without a backend round-trip."""
    return (
        DSS_EXPORT_PLOTLY_JS
        + "\nvoid window.dssExportPlotly("
        + json.dumps(root_id)
        + ", "
        + json.dumps(fmt)
        + ", "
        + json.dumps(stem)
        + ", "
        + json.dumps(legend or [])
        + ");"
    )


def purge_cluster_label_annotations_script(root_id: str) -> str:
    """Remove orphaned C-labels Plotly.react left in the live graphDiv.

    Older builds drew C1/C2 as scatter text and/or layout annotations. Plotly.react
    with a stable uirevision can keep those glyphs after Python stops sending them.
    This script deletes ``cluster-labels`` traces and null-pads plain C-annotations.
    """
    return (
        """
(() => {
  const root = document.getElementById(%s);
  const gd = (root || document).querySelector('.js-plotly-plot, .plotly-graph-div');
  if (!gd || typeof Plotly === 'undefined') return;

  const isCLabel = (t) => typeof t === 'string' && /^C\\d+$/.test(t);
  const data = Array.isArray(gd.data) ? gd.data : [];
  const drop = [];
  for (let i = 0; i < data.length; i++) {
    const tr = data[i] || {};
    if (tr.name === 'cluster-labels') {
      drop.push(i);
      continue;
    }
    const texts = tr.text;
    if (Array.isArray(texts) && texts.length && texts.every(isCLabel)) {
      drop.push(i);
    }
  }
  if (drop.length && typeof Plotly.deleteTraces === 'function') {
    Plotly.deleteTraces(gd, drop);
  }

  const src = (gd.layout && Array.isArray(gd.layout.annotations))
    ? gd.layout.annotations
    : [];
  let annChanged = false;
  const next = src.map((a) => {
    if (!a || a.text == null) return a;
    if (isCLabel(String(a.text))) {
      annChanged = true;
      return null;
    }
    return a;
  });
  if (annChanged) {
    const padTo = Math.max(next.length, 256);
    while (next.length < padTo) next.push(null);
    Plotly.relayout(gd, {annotations: next});
  }

  // Last resort: wipe the graphDiv; React remount (plot_mount_epoch) rebuilds it.
  if ((drop.length || annChanged) && typeof Plotly.purge === 'function') {
    try { Plotly.purge(gd); } catch (err) { /* remount will recover */ }
  }
})()
"""
        % json.dumps(root_id)
    )
