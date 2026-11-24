/**
 * Local Lightweight Canvas Charting Engine
 * Zero CDN dependencies, 100% offline, responsive, crisp retina rendering.
 */

class SimpleChart {
  /**
   * Render a Doughnut / Pie Chart
   * @param {HTMLCanvasElement} canvas
   * @param {Object} options { data: { labels: [], values: [], colors: [] } }
   */
  static doughnut(canvas, options) {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const width = canvas.clientWidth || 300;
    const height = canvas.clientHeight || 220;
    const dpr = window.devicePixelRatio || 1;

    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);

    const labels = options.data.labels || [];
    const values = options.data.values || [];
    const colors = options.data.colors || ['#2563eb', '#10b981', '#ef4444', '#f59e0b', '#8b5cf6'];
    const total = values.reduce((sum, v) => sum + v, 0);

    ctx.clearRect(0, 0, width, height);

    if (total === 0) {
      // Empty state
      ctx.fillStyle = '#94a3b8';
      ctx.font = '13px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('No data available', width / 2, height / 2);
      return;
    }

    const centerX = width * 0.38;
    const centerY = height / 2;
    const radius = Math.min(centerX, centerY) - 15;
    const innerRadius = radius * 0.58;

    let startAngle = -0.5 * Math.PI;

    for (let i = 0; i < values.length; i++) {
      const sliceAngle = (values[i] / total) * 2 * Math.PI;
      const endAngle = startAngle + sliceAngle;

      ctx.beginPath();
      ctx.arc(centerX, centerY, radius, startAngle, endAngle);
      ctx.arc(centerX, centerY, innerRadius, endAngle, startAngle, true);
      ctx.closePath();
      ctx.fillStyle = colors[i % colors.length];
      ctx.fill();

      startAngle = endAngle;
    }

    // Legend on the right
    const legendX = width * 0.72;
    let legendY = Math.max(20, centerY - (labels.length * 20) / 2);

    ctx.font = '12px -apple-system, sans-serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';

    for (let i = 0; i < labels.length; i++) {
      // Legend color block
      ctx.fillStyle = colors[i % colors.length];
      ctx.fillRect(legendX - 18, legendY - 6, 12, 12);

      // Label and count
      ctx.fillStyle = '#334155';
      ctx.fillText(`${labels[i]} (${values[i]})`, legendX, legendY);
      legendY += 22;
    }
  }

  /**
   * Render a Bar Chart
   * @param {HTMLCanvasElement} canvas
   * @param {Object} options { data: { labels: [], values: [], color: string } }
   */
  static bar(canvas, options) {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const width = canvas.clientWidth || 400;
    const height = canvas.clientHeight || 220;
    const dpr = window.devicePixelRatio || 1;

    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);

    const labels = options.data.labels || [];
    const values = options.data.values || [];
    const barColor = options.data.color || '#2563eb';
    const maxVal = Math.max(...values, 5);

    ctx.clearRect(0, 0, width, height);

    const padding = { top: 20, right: 20, bottom: 40, left: 40 };
    const chartW = width - padding.left - padding.right;
    const chartH = height - padding.top - padding.bottom;

    // Draw grid lines
    ctx.strokeStyle = '#e2e8f0';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padding.left, padding.top + chartH);
    ctx.lineTo(padding.left + chartW, padding.top + chartH);
    ctx.stroke();

    const barWidth = Math.min(45, (chartW / (labels.length || 1)) * 0.6);
    const gap = chartW / (labels.length || 1);

    for (let i = 0; i < labels.length; i++) {
      const val = values[i] || 0;
      const barH = (val / maxVal) * chartH;
      const x = padding.left + i * gap + (gap - barWidth) / 2;
      const y = padding.top + chartH - barH;

      // Bar
      ctx.fillStyle = barColor;
      ctx.beginPath();
      ctx.roundRect(x, y, barWidth, barH, [4, 4, 0, 0]);
      ctx.fill();

      // Value label on top of bar
      if (val > 0) {
        ctx.fillStyle = '#475569';
        ctx.font = '11px sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText(val.toString(), x + barWidth / 2, y - 5);
      }

      // X Axis Label
      ctx.fillStyle = '#64748b';
      ctx.font = '11px sans-serif';
      ctx.textAlign = 'center';
      const label = labels[i].length > 10 ? labels[i].substring(0, 9) + '..' : labels[i];
      ctx.fillText(label, x + barWidth / 2, padding.top + chartH + 18);
    }
  }
}

window.SimpleChart = SimpleChart;
