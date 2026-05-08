const readMeta = (name, fallback = "") => {
  const node = document.querySelector(`meta[name="${name}"]`);
  const value = node && typeof node.content === "string" ? node.content.trim() : "";
  return value || fallback;
};

const normaliseBase = (raw, defaultPath) => {
  const value = raw || defaultPath;
  try {
    return new URL(value, window.location.origin).href.replace(/\/+$/, "");
  } catch (_err) {
    const safe = value.startsWith("/") ? value : `/${value}`;
    return `${window.location.origin.replace(/\/+$/, "")}${safe}`;
  }
};

const API_BASE = normaliseBase(readMeta("api-base", "/api/v1"), "/api/v1");

const parseCsvMeta = (name, fallback = []) => {
  const raw = readMeta(name, "");
  if (!raw) {
    return fallback;
  }
  return raw
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
};

const generateId = () => {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `saved-${Date.now()}-${Math.random().toString(16).slice(2)}`;
};

const PREVIEW_CONFIG = (() => {
  const base = readMeta("preview-base", "/preview");
  const prefix = readMeta("preview-prefix", "20SCL");
  const sizes = parseCsvMeta("preview-sizes", ["0320", "0520", "0800", "1920"]);
  const defaultSize = readMeta(
    "preview-default-size",
    sizes.includes("0800") ? "0800" : sizes[sizes.length - 1] || "0800",
  );
  const thumbSize = readMeta("preview-thumb-size", sizes[0] || "0320");
  return {
    base: base.replace(/\/$/, "") || "/preview",
    prefixParts: prefix
      .split("/")
      .map((part) => part.trim())
      .filter(Boolean),
    sizes,
    defaultSize,
    thumbSize,
  };
})();

const GRID_FACETS = [
  "temperature",
  "humidity",
  "light_value",
  "quantized_6bit",
  "quantized_4bit",
  "quantized_3bit",
];
const TOP_FACETS = ["serial_number", "capture_weekday", "capture_hour", "capture_minute", "weather_code"];
const ALL_FACETS = [...GRID_FACETS, ...TOP_FACETS];

const NUMERIC_FILTERS = new Set([
  "temperature",
  "humidity",
  "light_value",
  "capture_hour",
  "capture_minute",
  "capture_weekday",
  "weather_code",
  "quantized_6bit",
  "quantized_4bit",
  "quantized_3bit",
]);

const parseSizeWidth = (size) => {
  const match = String(size ?? "").match(/(\d+)/);
  return match ? Number(match[1]) : null;
};

const DISPLAY_SIZE_ORDER = (() => {
  const order = [];
  const seen = new Set();
  const maxDisplayWidth = 800;
  const push = (size, force = false) => {
    if (!size) {
      return;
    }
    const value = String(size);
    if (seen.has(value)) {
      return;
    }
    const width = parseSizeWidth(value);
    if (!force && width !== null && width > maxDisplayWidth) {
      return;
    }
    seen.add(value);
    order.push(value);
  };
  push(PREVIEW_CONFIG.defaultSize, true);
  push(PREVIEW_CONFIG.sizes.includes("0800") ? "0800" : null, true);
  PREVIEW_CONFIG.sizes.forEach((size) => push(size));
  push(PREVIEW_CONFIG.thumbSize, true);
  return order;
})();

const buildPreviewCandidates = (record) => {
  if (!record || !state.projectId) {
    return [];
  }
  const seen = new Set();
  const candidates = [];
  DISPLAY_SIZE_ORDER.forEach((size) => {
    const url = buildPreviewUrl(record, size);
    if (url && !seen.has(url)) {
      seen.add(url);
      candidates.push({ size, url, width: parseSizeWidth(size) });
    }
  });
  return candidates;
};

const buildPreviewSrcsetFromCandidates = (candidates) => {
  const unique = [];
  const seenWidths = new Set();
  candidates.forEach((item) => {
    if (item.width && !seenWidths.has(item.width)) {
      seenWidths.add(item.width);
      unique.push(item);
    }
  });
  return unique
    .map((item) => `${item.url} ${item.width}w`)
    .join(", ");
};

const attachPreviewFallback = (img, candidates, startIndex = 0) => {
  if (!img || !Array.isArray(candidates) || candidates.length <= startIndex + 1) {
    if (img) {
      img.onerror = null;
    }
    return;
  }
  let nextIndex = startIndex + 1;
  img.onerror = () => {
    if (nextIndex >= candidates.length) {
      img.onerror = null;
      return;
    }
    img.removeAttribute("srcset");
    img.src = candidates[nextIndex].url;
    nextIndex += 1;
  };
};

const cssEscape = (value) => {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(String(value));
  }
  return String(value).replace(/"/g, '\\"').replace(/'/g, "\\'");
};

const stripExtension = (value) => {
  if (!value) {
    return "";
  }
  return String(value).replace(/\.[^.]+$/, "");
};

const summariseList = (values) => {
  if (!values || values.length === 0) {
    return "—";
  }
  if (values.length === 1) {
    return values[0];
  }
  const head = values.slice(0, 3);
  const remainder = values.length - head.length;
  return remainder > 0 ? `${head.join(", ")} … (${values.length})` : head.join(", ");
};

const normaliseString = (value) => {
  if (typeof value === "string" && value.trim() !== "") {
    return value.trim();
  }
  return null;
};

const extractCamera = (record) => {
  return (
    normaliseString(record.camera_model) ||
    normaliseString(record.metadata?.exif?.Model) ||
    normaliseString(record.metadata?.exif_meta?.Model) ||
    null
  );
};

const extractLens = (record) => {
  return (
    normaliseString(record.lens) ||
    normaliseString(record.metadata?.exif?.Lens) ||
    normaliseString(record.metadata?.exif_meta?.Lens) ||
    null
  );
};

const updateContextEquipment = (records) => {
  if (!dom.contextEquipment) {
    return;
  }
  const cameraSet = new Set();
  const lensSet = new Set();
  (records || []).forEach((record) => {
    const camera = extractCamera(record);
    if (camera) {
      cameraSet.add(camera);
    }
    const lens = extractLens(record);
    if (lens) {
      lensSet.add(lens);
    }
  });
  const cameras = summariseList(Array.from(cameraSet));
  const lenses = summariseList(Array.from(lensSet));
  dom.contextEquipment.textContent = `Camera: ${cameras} • Lens: ${lenses}`;
};

const getLightValue = (record) => {
  const candidates = [
    record.light_value,
    record.metadata?.exif?.LightValue,
    record.metadata?.exif_meta?.LightValue,
  ];
  for (const candidate of candidates) {
    const num = Number(candidate);
    if (Number.isFinite(num)) {
      return num;
    }
  }
  return null;
};

const parseNumericValue = (value) => {
  if (value === null || typeof value === "undefined") {
    return null;
  }
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === "string") {
    const match = value.match(/-?\d+(?:\.\d+)?/);
    if (match) {
      const parsed = Number(match[0]);
      return Number.isFinite(parsed) ? parsed : null;
    }
  }
  return null;
};

const getQuantizedValue = (record, bits) => {
  if (!record || !record.analysis) {
    return null;
  }
  const analysis = record.analysis;
  const quantized =
    analysis.quantized_avg ??
    analysis.quantizedAvg ??
    analysis.quantized ??
    analysis[`quantized_${bits}`] ??
    null;
  if (!quantized || typeof quantized !== "object") {
    return null;
  }
  const keyCandidates = [
    `${bits}bit`,
    `${bits}`,
    `${bits}_bit`,
    `${bits}Bit`,
    bits === 3 ? "threeBit" : bits === 4 ? "fourBit" : null,
  ].filter(Boolean);
  for (const key of keyCandidates) {
    if (Object.prototype.hasOwnProperty.call(quantized, key)) {
      const parsed = parseNumericValue(quantized[key]);
      if (parsed !== null) {
        return parsed;
      }
    }
  }
  return null;
};

const getCaptureDateKey = (record) => {
  const ts = record.capture_timestamp;
  if (!ts) {
    return null;
  }
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  const year = date.getUTCFullYear();
  const month = `${date.getUTCMonth() + 1}`.padStart(2, "0");
  const day = `${date.getUTCDate()}`.padStart(2, "0");
  return `${year}-${month}-${day}`;
};

const getDevicePixelRatio = () => {
  if (typeof window !== "undefined" && Number.isFinite(window.devicePixelRatio)) {
    return Math.max(1, Math.min(3, window.devicePixelRatio));
  }
  return 1;
};

const prepareCanvas = (canvas, cssWidth, cssHeight) => {
  if (!canvas) {
    return null;
  }
  const dpr = getDevicePixelRatio();
  const width = Math.max(1, Math.round(cssWidth));
  const height = Math.max(1, Math.round(cssHeight));
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  canvas.width = Math.max(1, Math.round(width * dpr));
  canvas.height = Math.max(1, Math.round(height * dpr));
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  return ctx;
};

const clearCanvas = (canvas, message) => {
  if (!canvas) {
    return;
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    return;
  }
  const dpr = getDevicePixelRatio();
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.restore();
  if (message) {
    const cssHeight = canvas.height / dpr;
    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "rgba(71, 85, 105, 0.7)";
    ctx.font = "12px Inter, system-ui, sans-serif";
    ctx.textBaseline = "middle";
    ctx.fillText(message, 12, cssHeight / 2);
    ctx.restore();
  }
};

const timelineFormatters = {
  detailed: new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }),
  day: new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }),
  month: new Intl.DateTimeFormat(undefined, { month: "short" }),
  monthYear: new Intl.DateTimeFormat(undefined, { month: "short", year: "numeric" }),
};

const formatTimelineLabel = (date, spanDays) => {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) {
    return "";
  }
  if (spanDays <= 1) {
    return timelineFormatters.detailed.format(date);
  }
  if (spanDays <= 31) {
    return timelineFormatters.day.format(date);
  }
  if (spanDays <= 180) {
    return timelineFormatters.month.format(date);
  }
  return timelineFormatters.monthYear.format(date);
};

const buildTimelineTicks = (timestamps, desiredTicks = 4) => {
  if (!Array.isArray(timestamps) || timestamps.length === 0) {
    return [];
  }
  const entries = [];
  timestamps.forEach((value, index) => {
    if (value === null || typeof value === "undefined") {
      return;
    }
    const date = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(date.getTime())) {
      return;
    }
    entries.push({ index, date });
  });
  if (entries.length === 0) {
    return [];
  }
  const first = entries[0].date;
  const last = entries[entries.length - 1].date;
  const spanMs = last.getTime() - first.getTime();
  const spanDays = spanMs <= 0 ? 0 : spanMs / 86400000;
  const tickCount = Math.max(2, Math.min(desiredTicks, entries.length));
  const ticks = [];
  for (let step = 0; step < tickCount; step += 1) {
    const fraction = tickCount === 1 ? 0 : step / (tickCount - 1);
    const target = Math.min(entries.length - 1, Math.round(fraction * (entries.length - 1)));
    const entry = entries[target];
    const label = formatTimelineLabel(entry.date, spanDays);
    if (!label) {
      continue;
    }
    ticks.push({ index: entry.index, label });
  }
  const unique = [];
  const seen = new Set();
  ticks.forEach((tick) => {
    const key = `${tick.index}-${tick.label}`;
    if (seen.has(key)) {
      return;
    }
    seen.add(key);
    unique.push(tick);
  });
  return unique;
};

const prepareLightDataset = (records, maxBars = 750) => {
  const entries = [];
  records.forEach((record) => {
    const value = getLightValue(record);
    if (value === null) {
      return;
    }
    const tsRaw = record.capture_timestamp ? new Date(record.capture_timestamp) : null;
    const timestamp = tsRaw && !Number.isNaN(tsRaw.getTime()) ? tsRaw.getTime() : null;
    const q3 = getQuantizedValue(record, 3);
    const q4 = getQuantizedValue(record, 4);
    const q6 = getQuantizedValue(record, 6);
    entries.push({ value, timestamp, q3, q4, q6 });
  });
  if (entries.length === 0) {
    return { values: [], min: 0, max: 0, timestamps: [] };
  }
  entries.sort((a, b) => {
    const timeA = Number.isFinite(a.timestamp) ? a.timestamp : 0;
    const timeB = Number.isFinite(b.timestamp) ? b.timestamp : 0;
    return timeA - timeB;
  });
  const rawValues = entries.map((entry) => entry.value);
  const min = Math.min(...rawValues);
  const max = Math.max(...rawValues);
  let dataset = entries;
  if (entries.length > maxBars && maxBars > 0) {
    const bucketSize = Math.ceil(entries.length / maxBars);
    const reduced = [];
    for (let index = 0; index < entries.length; index += bucketSize) {
      const slice = entries.slice(index, index + bucketSize);
      if (slice.length === 0) {
        continue;
      }
      const avg = slice.reduce((total, item) => total + item.value, 0) / slice.length;
      const midpoint = slice[Math.floor(slice.length / 2)] ?? slice[0];
      const quantized3Values = slice
        .map((item) => (Number.isFinite(item.q3) ? item.q3 : null))
        .filter((item) => item !== null);
      const quantized4Values = slice
        .map((item) => (Number.isFinite(item.q4) ? item.q4 : null))
        .filter((item) => item !== null);
      const quantized6Values = slice
        .map((item) => (Number.isFinite(item.q6) ? item.q6 : null))
        .filter((item) => item !== null);
      const avgQ3 =
        quantized3Values.length > 0
          ? quantized3Values.reduce((total, item) => total + item, 0) / quantized3Values.length
          : null;
      const avgQ4 =
        quantized4Values.length > 0
          ? quantized4Values.reduce((total, item) => total + item, 0) / quantized4Values.length
          : null;
      const avgQ6 =
        quantized6Values.length > 0
          ? quantized6Values.reduce((total, item) => total + item, 0) / quantized6Values.length
          : null;
      reduced.push({
        value: avg,
        timestamp: midpoint.timestamp,
        q3: avgQ3,
        q4: avgQ4,
        q6: avgQ6,
      });
    }
    dataset = reduced;
  }
  return {
    values: dataset.map((entry) => entry.value),
    min,
    max,
    timestamps: dataset.map((entry) => entry.timestamp),
    quantized3: dataset.map((entry) => (Number.isFinite(entry.q3) ? entry.q3 : null)),
    quantized4: dataset.map((entry) => (Number.isFinite(entry.q4) ? entry.q4 : null)),
    quantized6: dataset.map((entry) => (Number.isFinite(entry.q6) ? entry.q6 : null)),
  };
};

const renderLightTimelineCanvas = (canvas, dataset, options = {}) => {
  if (!canvas) {
    return;
  }
  const { values, min, max, timestamps } = dataset;
  const quantized3Series = Array.isArray(dataset.quantized3) ? dataset.quantized3 : null;
  const quantized4Series = Array.isArray(dataset.quantized4) ? dataset.quantized4 : null;
  const quantized6Series = Array.isArray(dataset.quantized6) ? dataset.quantized6 : null;
  if (!values || values.length === 0) {
    clearCanvas(canvas, "No light value data");
    return;
  }
  const targetWidth = options.targetWidth ?? 600;
  const targetHeight = options.targetHeight ?? 200;
  const leftMargin = options.leftMargin ?? 60;
  const rightMargin = options.rightMargin ?? 16;
  const topMargin = options.topMargin ?? 12;
  const bottomMargin = options.bottomMargin ?? 44;
  const minBarWidth = Math.max(1, options.barWidth ?? 2);
  const containerWidth = canvas.parentElement ? canvas.parentElement.clientWidth : 0;
  const previousWidth = Number(canvas.dataset.lastWidth);
  let cssWidth;
  const dynamicWidth = Object.prototype.hasOwnProperty.call(options, "dynamicWidth")
    ? options.dynamicWidth
    : true;
  if (dynamicWidth === false) {
    cssWidth = Math.max(targetWidth, leftMargin + rightMargin + minBarWidth * values.length);
  } else {
    const fallbackWidth = Number.isFinite(previousWidth) ? previousWidth : targetWidth;
    cssWidth = containerWidth > 0 ? containerWidth : fallbackWidth;
  }
  let cssHeight = options.height ?? (canvas.clientHeight || canvas.height || targetHeight);
  if (!Number.isFinite(cssHeight) || cssHeight <= 0) {
    cssHeight = targetHeight;
  }
  const aspectRatio =
    Number.isFinite(options.aspectRatio) && options.aspectRatio > 0 ? Number(options.aspectRatio) : null;
  if (aspectRatio) {
    const ratioHeight = cssWidth / aspectRatio;
    cssHeight = Math.max(1, ratioHeight);
  }
  let usableWidth = Math.max(1, cssWidth - leftMargin - rightMargin);
  let barWidth = Math.max(minBarWidth, Math.floor(usableWidth / values.length));
  if (dynamicWidth !== false && barWidth < minBarWidth) {
    barWidth = minBarWidth;
    cssWidth = leftMargin + rightMargin + barWidth * values.length;
    usableWidth = Math.max(1, cssWidth - leftMargin - rightMargin);
  }
  const ctx = prepareCanvas(canvas, cssWidth, cssHeight);
  if (!ctx) {
    return;
  }
  canvas.dataset.lastWidth = String(cssWidth);
  ctx.clearRect(0, 0, cssWidth, cssHeight);
  const usableHeight = Math.max(1, cssHeight - topMargin - bottomMargin);
  const zeroRange = max === min;
  const range = zeroRange ? 1 : max - min;
  const drawGuides = Object.prototype.hasOwnProperty.call(options, "drawGuides")
    ? options.drawGuides !== false
    : true;

  ctx.fillStyle = "rgba(15, 23, 42, 0.04)";
  ctx.fillRect(leftMargin, topMargin, usableWidth, usableHeight);

  if (drawGuides) {
    ctx.strokeStyle = "rgba(148, 163, 184, 0.35)";
    ctx.lineWidth = 1;
    ctx.fillStyle = "rgba(30, 41, 59, 0.75)";
    ctx.font = "11px Inter, system-ui, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    const startLine = Math.ceil(min);
    const endLine = Math.floor(max);
    for (let value = startLine; value <= endLine; value += 1) {
      const norm = (value - min) / range;
      const y = topMargin + usableHeight - norm * usableHeight;
      ctx.beginPath();
      ctx.moveTo(leftMargin, y);
      ctx.lineTo(cssWidth - rightMargin, y);
      ctx.stroke();
      ctx.fillText(String(value), leftMargin - 8, y);
    }
  }

  values.forEach((value, index) => {
    const norm = zeroRange ? 0.5 : (value - min) / range;
    const hue = 200 - norm * 200;
    ctx.fillStyle = `hsl(${Math.max(0, Math.min(200, hue))}, 80%, ${45 + norm * 15}%)`;
    const barHeight = Math.max(1, norm * usableHeight);
    const x = leftMargin + index * barWidth;
    const y = topMargin + usableHeight - barHeight;
    ctx.fillRect(x, y, Math.max(1, barWidth - 1), barHeight);
  });

  ctx.strokeStyle = "rgba(100, 116, 139, 0.45)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(leftMargin, cssHeight - bottomMargin);
  ctx.lineTo(cssWidth - rightMargin, cssHeight - bottomMargin);
  ctx.stroke();

  const drawQuantizedLine = (series, color, dash = []) => {
    if (!Array.isArray(series) || series.length === 0) {
      return;
    }
    const numericValues = series.filter((item) => Number.isFinite(item));
    if (numericValues.length === 0) {
      return;
    }
    const seriesMin = Math.min(...numericValues);
    const seriesMax = Math.max(...numericValues);
    const seriesRange = seriesMax - seriesMin;
    const overlayHeight = usableHeight * 0.75;
    const midY = topMargin + usableHeight / 2;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.6;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.globalAlpha = 0.9;
    ctx.setLineDash(dash);
    let segmentActive = false;
    for (let index = 0; index < series.length; index += 1) {
      const value = Number(series[index]);
      if (!Number.isFinite(value)) {
        if (segmentActive) {
          ctx.stroke();
          segmentActive = false;
        }
        continue;
      }
      const normRaw = seriesRange === 0 ? 0.5 : (value - seriesMin) / seriesRange;
      const norm = Math.max(0, Math.min(1, normRaw));
      const offset = (norm - 0.5) * overlayHeight;
      const x = leftMargin + index * barWidth + barWidth / 2;
      const y = midY - offset;
      if (!segmentActive) {
        ctx.beginPath();
        ctx.moveTo(x, y);
        segmentActive = true;
      } else {
        ctx.lineTo(x, y);
      }
    }
    if (segmentActive) {
      ctx.stroke();
    }
    ctx.restore();
  };

  drawQuantizedLine(quantized6Series, "#0ea5e9");
  drawQuantizedLine(quantized4Series, "#7c3aed");
  drawQuantizedLine(quantized3Series, "#f97316", [5, 4]);

  if (Array.isArray(timestamps) && timestamps.length > 0) {
    const desiredTicks = Math.max(2, Math.min(6, Math.floor(usableWidth / 160)));
    const ticks = buildTimelineTicks(timestamps, desiredTicks);
    ctx.fillStyle = "rgba(30, 41, 59, 0.8)";
    ctx.font = "11px Inter, system-ui, sans-serif";
    ctx.textBaseline = "top";
    ctx.textAlign = "center";
    let lastDrawnX = -Infinity;
    const minSpacing = 48;
    ticks.forEach((tick) => {
      const x = leftMargin + tick.index * barWidth + barWidth / 2;
      if (x < leftMargin || x > cssWidth - rightMargin) {
        return;
      }
      if (x - lastDrawnX < minSpacing) {
        return;
      }
      ctx.fillText(tick.label, x, cssHeight - bottomMargin + 6);
      lastDrawnX = x;
    });
  }

  ctx.font = "11px Inter, system-ui, sans-serif";
  ctx.fillStyle = "rgba(30, 41, 59, 0.7)";
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  if (!Number.isNaN(min)) {
    ctx.fillText(`${min.toFixed(1)}`, leftMargin, cssHeight - bottomMargin + 20);
  }
  ctx.textAlign = "right";
  if (!Number.isNaN(max)) {
    ctx.fillText(`${max.toFixed(1)}`, cssWidth - rightMargin, cssHeight - bottomMargin + 20);
  }
};

const renderLightTimeline = (records, options = {}) => {
  const canvas = options.canvas || dom.lightTimeline;
  if (!canvas) {
    return;
  }
  const dataset = prepareLightDataset(records, options.maxBars);
  if (!dataset.values || dataset.values.length === 0) {
    clearCanvas(canvas, "No light value data");
    return;
  }
  const canvasOptions = {
    drawGuides: options.drawGuides,
    dynamicWidth: options.dynamicWidth,
    barWidth: options.barWidth,
    targetWidth: options.targetWidth,
    targetHeight: options.targetHeight,
    leftMargin: options.leftMargin,
    rightMargin: options.rightMargin,
    topMargin: options.topMargin,
    bottomMargin: options.bottomMargin,
    aspectRatio: options.aspectRatio,
  };
  if (Object.prototype.hasOwnProperty.call(options, "height")) {
    canvasOptions.height = options.height;
  } else if (canvas.clientHeight) {
    canvasOptions.height = canvas.clientHeight;
  } else if (canvas.height) {
    canvasOptions.height = canvas.height;
  }
  renderLightTimelineCanvas(canvas, dataset, canvasOptions);
};

const buildDailyDataset = (records) => {
  const counts = new Map();
  let minDate = null;
  let maxDate = null;
  records.forEach((record) => {
    const key = getCaptureDateKey(record);
    if (!key) {
      return;
    }
    counts.set(key, (counts.get(key) ?? 0) + 1);
    if (!minDate || key < minDate) {
      minDate = key;
    }
    if (!maxDate || key > maxDate) {
      maxDate = key;
    }
  });

  const summaryStart = state.projectSummary?.earliest_capture;
  const summaryEnd = state.projectSummary?.latest_capture;
  const startKey = summaryStart ? getCaptureDateKey({ capture_timestamp: summaryStart }) : minDate;
  const endKey = summaryEnd ? getCaptureDateKey({ capture_timestamp: summaryEnd }) : maxDate;
  if (!startKey || !endKey) {
    return { counts: [], max: 0, keys: [] };
  }

  const start = new Date(`${startKey}T00:00:00Z`);
  const end = new Date(`${endKey}T00:00:00Z`);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end < start) {
    return { counts: [], max: 0, keys: [] };
  }

  const results = [];
  const keys = [];
  const cursor = new Date(start);
  while (cursor <= end) {
    const key = `${cursor.getUTCFullYear()}-${`${cursor.getUTCMonth() + 1}`.padStart(2, "0")}-${`${cursor.getUTCDate()}`.padStart(2, "0")}`;
    results.push(counts.get(key) ?? 0);
    keys.push(key);
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  const maxCount = results.length > 0 ? Math.max(...results) : 0;
  return { counts: results, max: maxCount, keys };
};

const renderDailyTimelineCanvas = (canvas, dataset, options = {}) => {
  if (!canvas) {
    return;
  }
  const { counts, max, keys } = dataset;
  if (!counts || counts.length === 0 || max === 0) {
    clearCanvas(canvas, "No daily data");
    return;
  }
  const targetWidth = options.targetWidth ?? 600;
  const targetHeight = options.targetHeight ?? 180;
  const leftMargin = options.leftMargin ?? 60;
  const rightMargin = options.rightMargin ?? 16;
  const topMargin = options.topMargin ?? 10;
  const bottomMargin = options.bottomMargin ?? 44;
  const minBarWidth = Math.max(1, options.barWidth ?? 3);
  const containerWidth = canvas.parentElement ? canvas.parentElement.clientWidth : 0;
  const previousWidth = Number(canvas.dataset.lastWidth);
  let cssWidth;
  const dynamicWidth = Object.prototype.hasOwnProperty.call(options, "dynamicWidth")
    ? options.dynamicWidth
    : true;
  if (dynamicWidth === false) {
    cssWidth = Math.max(targetWidth, leftMargin + rightMargin + minBarWidth * counts.length);
  } else {
    const fallbackWidth = Number.isFinite(previousWidth) ? previousWidth : targetWidth;
    cssWidth = containerWidth > 0 ? containerWidth : fallbackWidth;
  }
  let cssHeight = options.height ?? (canvas.clientHeight || canvas.height || targetHeight);
  if (!Number.isFinite(cssHeight) || cssHeight <= 0) {
    cssHeight = targetHeight;
  }
  const aspectRatio =
    Number.isFinite(options.aspectRatio) && options.aspectRatio > 0 ? Number(options.aspectRatio) : null;
  if (aspectRatio) {
    const ratioHeight = cssWidth / aspectRatio;
    cssHeight = Math.max(1, ratioHeight);
  }
  let usableWidth = Math.max(1, cssWidth - leftMargin - rightMargin);
  let barWidth = Math.max(minBarWidth, Math.floor(usableWidth / counts.length));
  if (dynamicWidth !== false && barWidth < minBarWidth) {
    barWidth = minBarWidth;
    cssWidth = leftMargin + rightMargin + barWidth * counts.length;
    usableWidth = Math.max(1, cssWidth - leftMargin - rightMargin);
  }
  const ctx = prepareCanvas(canvas, cssWidth, cssHeight);
  if (!ctx) {
    return;
  }
  canvas.dataset.lastWidth = String(cssWidth);
  ctx.clearRect(0, 0, cssWidth, cssHeight);

  const usableHeight = Math.max(1, cssHeight - topMargin - bottomMargin);
  ctx.fillStyle = "rgba(15, 23, 42, 0.035)";
  ctx.fillRect(leftMargin, topMargin, usableWidth, usableHeight);

  const guides = options.guides ?? 4;
  if (guides > 0) {
    ctx.strokeStyle = "rgba(148, 163, 184, 0.3)";
    ctx.fillStyle = "rgba(30, 41, 59, 0.75)";
    ctx.font = "11px Inter, system-ui, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    for (let step = 1; step <= guides; step += 1) {
      const value = Math.round((max / guides) * step);
      const norm = value / max;
      const y = topMargin + usableHeight - norm * usableHeight;
      ctx.beginPath();
      ctx.moveTo(leftMargin, y);
      ctx.lineTo(cssWidth - rightMargin, y);
      ctx.stroke();
      ctx.fillText(String(value), leftMargin - 8, y);
    }
  }

  counts.forEach((count, index) => {
    const norm = max === 0 ? 0 : count / max;
    const lightness = 88 - norm * 48;
    ctx.fillStyle = `hsl(210, 60%, ${Math.max(32, lightness)}%)`;
    const barHeight = Math.max(1, norm * usableHeight);
    const x = leftMargin + index * barWidth;
    const y = topMargin + usableHeight - barHeight;
    ctx.fillRect(x, y, Math.max(1, barWidth - 1), barHeight);
  });

  ctx.strokeStyle = "rgba(100, 116, 139, 0.45)";
  ctx.beginPath();
  ctx.moveTo(leftMargin, cssHeight - bottomMargin);
  ctx.lineTo(cssWidth - rightMargin, cssHeight - bottomMargin);
  ctx.stroke();

  if (Array.isArray(keys) && keys.length > 0) {
    const timestampCandidates = keys.map((key) => `${key}T00:00:00Z`);
    const desiredTicks = Math.max(2, Math.min(6, Math.floor(usableWidth / 160)));
    const ticks = buildTimelineTicks(timestampCandidates, desiredTicks);
    ctx.textBaseline = "top";
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(30, 41, 59, 0.8)";
    ctx.font = "11px Inter, system-ui, sans-serif";
    let lastX = -Infinity;
    const minSpacing = 48;
    ticks.forEach((tick) => {
      const x = leftMargin + tick.index * barWidth + barWidth / 2;
      if (x < leftMargin || x > cssWidth - rightMargin) {
        return;
      }
      if (x - lastX < minSpacing) {
        return;
      }
      ctx.fillText(tick.label, x, cssHeight - bottomMargin + 6);
      lastX = x;
    });
  }
};

const renderDailyTimeline = (records, options = {}) => {
  const canvas = options.canvas || dom.dailyTimeline;
  if (!canvas) {
    return;
  }
  const dataset = buildDailyDataset(records);
  if (dataset.counts.length === 0) {
    clearCanvas(canvas, "No daily data");
    return;
  }
  const canvasOptions = {
    dynamicWidth: options.dynamicWidth,
    barWidth: options.barWidth,
    targetWidth: options.targetWidth,
    targetHeight: options.targetHeight,
    leftMargin: options.leftMargin,
    rightMargin: options.rightMargin,
    topMargin: options.topMargin,
    bottomMargin: options.bottomMargin,
    guides: options.guides,
    aspectRatio: options.aspectRatio,
  };
  if (Object.prototype.hasOwnProperty.call(options, "height")) {
    canvasOptions.height = options.height;
  } else if (canvas.clientHeight) {
    canvasOptions.height = canvas.clientHeight;
  } else if (canvas.height) {
    canvasOptions.height = canvas.height;
  }
  renderDailyTimelineCanvas(canvas, dataset, canvasOptions);
};

const renderTimelines = (records) => {
  renderLightTimeline(records, {
    targetWidth: 1800,
    targetHeight: 180,
    topMargin: 8,
    bottomMargin: 32,
    leftMargin: 48,
    rightMargin: 12,
    barWidth: 2,
    aspectRatio: 4,
  });
  renderDailyTimeline(records, {
    targetWidth: 1800,
    targetHeight: 150,
    topMargin: 8,
    bottomMargin: 30,
    leftMargin: 48,
    rightMargin: 12,
    guides: 3,
    barWidth: 2,
    aspectRatio: 4,
  });
};

const closeTimelineModal = () => {
  if (dom.timelineModal) {
    dom.timelineModal.hidden = true;
  }
};

const fetchAllRecords = async () => {
  const collected = [];
  const totalTarget =
    state.totalKnown && Number.isFinite(state.totalCount) && state.totalCount > 0
      ? Math.min(state.totalCount, 10000)
      : 10000;
  let offset = 0;
  const chunk = 1000;
  const baseParams = buildFilterParams();
  while (offset < totalTarget) {
    const params = new URLSearchParams(baseParams);
    params.set("limit", String(Math.min(chunk, totalTarget - offset)));
    params.set("offset", String(offset));
    const url = buildApiUrl(`/projects/${encodeURIComponent(state.projectId)}/images`, params);
    const data = await safeFetchJson(url);
    if (!Array.isArray(data.data) || data.data.length === 0) {
      break;
    }
    collected.push(...data.data);
    offset += data.data.length;
    const reportedTotal = Number.isFinite(data.total) ? Number(data.total) : null;
    if (reportedTotal !== null && offset >= reportedTotal) {
      break;
    }
    if (data.has_more === false) {
      break;
    }
    if (offset >= totalTarget) {
      break;
    }
  }
  return collected;
};

const beginFullTimelineLoad = (token) => {
  if (state.fullRecordsComplete) {
    return Promise.resolve(state.fullRecords);
  }
  if (state.fullRecordsPromise) {
    return state.fullRecordsPromise;
  }
  const promise = (async () => {
    try {
      const records = await fetchAllRecords();
      if (token !== state.requestToken) {
        return null;
      }
      state.fullRecords = Array.isArray(records) ? records : [];
      state.fullRecordsComplete = true;
      renderTimelines(state.fullRecords);
      return state.fullRecords;
    } catch (error) {
      if (token === state.requestToken) {
        console.error(error);
      }
      throw error;
    } finally {
      if (token === state.requestToken) {
        state.fullRecordsPromise = null;
      }
    }
  })();
  state.fullRecordsPromise = promise;
  return promise;
};

const openTimelineModal = async () => {
  if (!state.projectId || !dom.lightTimelineFull || !dom.timelineModal) {
    return;
  }
  try {
    setStatus("Building full timeline…", "busy");
    if (dom.lightTimelineButton) {
      dom.lightTimelineButton.disabled = true;
    }
    const token = state.requestToken;
    if (!state.fullRecordsComplete) {
      const pending = beginFullTimelineLoad(token);
      if (pending) {
        await pending;
      }
    }
    if (token !== state.requestToken) {
      return;
    }
    const records = state.fullRecordsComplete ? state.fullRecords : state.results;
    if (!Array.isArray(records) || records.length === 0) {
      setStatus("No records available for timeline", "error");
      if (dom.lightTimelineButton) {
        dom.lightTimelineButton.disabled = state.results.length === 0;
      }
      return;
    }
    renderLightTimeline(records, {
      canvas: dom.lightTimelineFull,
      maxBars: Number.MAX_SAFE_INTEGER,
      dynamicWidth: false,
      barWidth: 2,
      targetWidth: 3000,
      targetHeight: 500,
      drawGuides: true,
    });
    renderDailyTimeline(records, {
      canvas: dom.dailyTimelineFull,
      dynamicWidth: false,
      barWidth: 4,
      targetWidth: 3000,
      targetHeight: 500,
      guides: 4,
    });
    dom.timelineModal.hidden = false;
    setStatus(`Complete timeline plotted (${records.length} records).`, "idle");
  } catch (error) {
    console.error(error);
    setStatus(`Failed to build full timeline: ${error.message}`, "error");
  } finally {
    if (dom.lightTimelineButton) {
      dom.lightTimelineButton.disabled = state.results.length === 0;
    }
  }
};

const WEEKDAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

const WEATHER_ICON_MAP = [
  { codes: [0], icon: "code_0_clear_sky.svg", label: "Clear sky" },
  { codes: [1, 2, 3], icon: "code_1-3_mainly_cloudy.svg", label: "Mainly cloudy" },
  { codes: [45, 48], icon: "code_45-48_fog.svg", label: "Fog" },
  { codes: [51, 52, 53, 55], icon: "code_51-55_drizzle.svg", label: "Drizzle" },
  { codes: [56, 57], icon: "code_56-57_freezing_drizzle.svg", label: "Freezing drizzle" },
  { codes: [61, 63, 65], icon: "code_61-65_rain.svg", label: "Rain" },
  { codes: [66, 67], icon: "code_66-67_freezing_rain.svg", label: "Freezing rain" },
  { codes: [71, 73, 75], icon: "code_71-75_snow.svg", label: "Snow" },
  { codes: [77], icon: "code_77_snow_grains.svg", label: "Snow grains" },
  { codes: [80, 81, 82], icon: "code_80-82_rain_showers.svg", label: "Rain showers" },
  { codes: [85, 86], icon: "code_85-86_snow_showers.svg", label: "Snow showers" },
  { codes: [95], icon: "code_95_thunderstorm.svg", label: "Thunderstorm" },
  { codes: [96, 99], icon: "code_96-99_thunderstorm_hail.svg", label: "Thunderstorm w/ hail" },
];

const WEATHER_CODE_LABEL = new Map();
WEATHER_ICON_MAP.forEach((entry) => {
  entry.codes.forEach((code) => {
    WEATHER_CODE_LABEL.set(String(code), entry.label);
  });
});

const state = {
  projects: [],
  projectMap: new Map(),
  projectId: null,
  projectSummary: null,
  facets: {},
  filters: {
    date_from: "",
    date_to: "",
    temperature: [],
    humidity: [],
    light_value: [],
    serial_number: [],
    capture_hour: [],
    capture_minute: [],
    capture_weekday: [],
    weather_code: [],
    quantized_6bit: [],
    quantized_4bit: [],
    quantized_3bit: [],
  },
  page: 1,
  limit: 100,
  lastCount: 0,
  totalCount: 0,
  totalKnown: false,
  hasMore: false,
  loading: false,
  results: [],
  requestToken: 0,
  previewRecord: null,
  previewIndex: -1,
  fullRecords: [],
  fullRecordsComplete: false,
  fullRecordsPromise: null,
  activeTab: "tab-results",
  pinnedTab: "tab-results",
  renderStats: {
    loading: false,
    total: 0,
    sizes: [],
  },
  renderStatsRequestId: 0,
  renderStatsDirty: false,
  savedQueries: [],
};

const loupeState = {
  active: false,
  scale: 1,
  minScale: 1,
  maxScale: 4,
  translateX: 0,
  translateY: 0,
  pointerId: null,
  isPanning: false,
  pointerOriginX: 0,
  pointerOriginY: 0,
  originTranslateX: 0,
  originTranslateY: 0,
};

const dom = {
  status: document.getElementById("app-status"),
  contextStatus: document.getElementById("context-status"),
  contextProject: document.getElementById("context-project"),
  contextCount: document.getElementById("context-count"),
  contextEarliest: document.getElementById("context-earliest"),
  contextLatest: document.getElementById("context-latest"),
  contextMatches: document.getElementById("context-matches"),
  contextEquipment: document.getElementById("context-equipment"),
  activeFilters: document.getElementById("active-filters"),
  projectSelect: document.getElementById("project-select"),
  queryForm: document.getElementById("query-form"),
  dateFrom: document.getElementById("date-from"),
  dateTo: document.getElementById("date-to"),
  runButton: document.getElementById("run-query"),
  resetButton: document.getElementById("reset-filters"),
  nukeButton: document.getElementById("nuke-cache"),
  renderSizeGroup: document.getElementById("render-size-group"),
  renderFpsInput: document.getElementById("render-fps"),
  renderVideoButton: document.getElementById("render-video"),
  renderOutputMode: document.getElementById("render-output-mode"),
  renderOverlayToggle: document.getElementById("render-overlay-toggle"),
  renderOverlayOptions: document.getElementById("render-overlay-options"),
  renderOverlayFontSize: document.getElementById("render-overlay-font"),
  renderOverlayTextColor: document.getElementById("render-overlay-text-color"),
  renderOverlayBackgroundColor: document.getElementById("render-overlay-bg-color"),
  renderOverlayTransparent: document.getElementById("render-overlay-transparent"),
  renderTotalFrames: document.getElementById("render-total-frames"),
  renderStatsMessage: document.getElementById("render-stats-message"),
  renderStatsTable: document.getElementById("render-stats-table"),
  renderStatsTableBody: document.querySelector("#render-stats-table tbody"),
  encoderLiteInput: document.getElementById("encoder-lite-input"),
  encoderLiteOutput: document.getElementById("encoder-lite-output"),
  encoderLiteCodec: document.getElementById("encoder-lite-codec"),
  encoderLitePreset: document.getElementById("encoder-lite-preset"),
  encoderLiteCrf: document.getElementById("encoder-lite-crf"),
  encoderLiteAudio: document.getElementById("encoder-lite-audio"),
  encoderLiteCommand: document.getElementById("encoder-lite-command"),
  encoderLiteCopy: document.getElementById("encoder-lite-copy"),
  saveQueryName: document.getElementById("save-query-name"),
  saveQueryDescription: document.getElementById("save-query-description"),
  saveQueryButton: document.getElementById("save-query"),
  saveQueryStatus: document.getElementById("save-query-status"),
  savedQueriesList: document.getElementById("saved-queries-list"),
  tabButtons: Array.from(document.querySelectorAll(".tab-toggle")),
  tabPanels: new Map(Array.from(document.querySelectorAll(".tab-panel")).map((node) => [node.id, node])),
  facetLists: new Map(
    ALL_FACETS.map((facet) => [facet, document.querySelector(`[data-facet-list="${facet}"]`)]),
  ),
  resultsSummary: document.getElementById("results-summary"),
  resultsMeta: document.getElementById("results-meta"),
  resultsGrid: document.getElementById("results-grid"),
  resultsEmpty: document.getElementById("results-empty"),
  prevPage: document.getElementById("prev-page"),
  nextPage: document.getElementById("next-page"),
  firstPage: document.getElementById("first-page"),
  lastPage: document.getElementById("last-page"),
  pageJumpInput: document.getElementById("page-jump"),
  pageJumpGo: document.getElementById("page-jump-go"),
  pageIndicator: document.getElementById("page-indicator"),
  downloadCsv: document.getElementById("download-csv"),
  downloadExcel: document.getElementById("download-excel"),
  lightTimeline: document.getElementById("light-timeline"),
  dailyTimeline: document.getElementById("daily-timeline"),
  lightTimelineButton: document.getElementById("full-light-timeline"),
  timelineModal: document.getElementById("timeline-modal"),
  timelineClose: document.getElementById("timeline-close"),
  lightTimelineFull: document.getElementById("light-timeline-full"),
  dailyTimelineFull: document.getElementById("daily-timeline-full"),
  previewModal: document.getElementById("preview-modal"),
  previewClose: document.getElementById("preview-close"),
  previewImage: document.getElementById("preview-image"),
  previewDetails: document.getElementById("preview-details"),
  histogramRgb: document.getElementById("histogram-rgb"),
  histogramRgbStatus: document.getElementById("histogram-rgb-status"),
  histogramGray: document.getElementById("histogram-gray"),
  histogramGrayStatus: document.getElementById("histogram-gray-status"),
  histogramBinned: document.getElementById("histogram-binned"),
  histogramBinnedStatus: document.getElementById("histogram-binned-status"),
  previewPrev: document.getElementById("preview-prev"),
  previewNext: document.getElementById("preview-next"),
  previewLoupe: document.getElementById("preview-loupe"),
  loupeOverlay: document.getElementById("loupe-overlay"),
  loupeStage: document.getElementById("loupe-stage"),
  loupeImage: document.getElementById("loupe-image"),
  loupeClose: document.getElementById("loupe-close"),
};

const AUTO_RUN_DELAY = 500;
let autoRunTimer = null;
const RENDER_STATS_DELAY = 600;
let renderStatsTimer = null;
const cancelAutoRun = () => {
  if (autoRunTimer !== null) {
    window.clearTimeout(autoRunTimer);
    autoRunTimer = null;
  }
};

const scheduleAutoRun = () => {
  if (!state.projectId) {
    return;
  }
  cancelAutoRun();
  autoRunTimer = window.setTimeout(async () => {
    autoRunTimer = null;
    if (!state.projectId) {
      return;
    }
    state.page = 1;
    await loadResults();
  }, AUTO_RUN_DELAY);
};

const updateContextMatches = (text) => {
  if (!dom.contextMatches) {
    return;
  }
  dom.contextMatches.textContent = text;
};

const floatFormat = new Intl.NumberFormat(undefined, {
  maximumFractionDigits: 1,
  minimumFractionDigits: 0,
});

const evFormat = new Intl.NumberFormat(undefined, {
  maximumFractionDigits: 1,
  minimumFractionDigits: 1,
});

const integerFormat = new Intl.NumberFormat();

const clamp = (value, min, max) => {
  return Math.min(Math.max(value, min), max);
};

const isoDateOnly = (iso) => {
  if (!iso) {
    return "";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toISOString().slice(0, 10);
};

const formatDateDisplay = (iso) => {
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    timeZone: "UTC",
  }).format(date);
};

const formatDateTime = (iso) => {
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  }).format(date);
};

const formatWeatherCode = (code) => {
  if (code === null || typeof code === "undefined") {
    return null;
  }
  const numeric = Number(code);
  if (!Number.isFinite(numeric)) {
    return null;
  }
  const label = WEATHER_CODE_LABEL.get(String(numeric));
  return label ? `${label} (${numeric})` : `Weather code ${numeric}`;
};

const setStatus = (message, mode = "idle") => {
  dom.status.textContent = message;
  dom.status.classList.remove("status-idle", "status-busy", "status-error");
  const className = `status-${mode}`;
  dom.status.classList.add(className);
  if (mode === "error") {
    dom.contextStatus.textContent = message;
  } else if (mode !== "busy") {
    dom.contextStatus.textContent = message;
  }
};

const buildApiUrl = (path, params) => {
  const cleanPath = path.startsWith("/") ? path.slice(1) : path;
  const url = new URL(`${API_BASE}/${cleanPath}`);
  if (params) {
    params.forEach((value, key) => {
      url.searchParams.append(key, value);
    });
  }
  return url.toString();
};

const safeFetchJson = async (url, options) => {
  const response = await fetch(url, {
    headers: {
      Accept: "application/json",
    },
    ...options,
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`Request failed (${response.status}): ${text || response.statusText}`);
  }
  return response.json();
};

const readErrorResponse = async (response) => {
  try {
    const data = await response.clone().json();
    if (data && typeof data.detail === "string") {
      return data.detail;
    }
    if (typeof data === "string") {
      return data;
    }
  } catch (_err) {
    // fall through to text
  }
  try {
    const text = await response.text();
    if (text) {
      return text;
    }
  } catch (_err) {
    // ignore
  }
  return `Request failed (${response.status})`;
};

const populateProjectSelect = () => {
  dom.projectSelect.innerHTML = '<option value="" disabled selected>Select project…</option>';
  state.projects.forEach((project) => {
    const option = document.createElement("option");
    option.value = project.project_id;
    option.textContent = `${project.project_id} (${integerFormat.format(project.image_count)})`;
    dom.projectSelect.appendChild(option);
  });
};

const getRenderSizeRadios = () => {
  if (!dom.renderSizeGroup) {
    return [];
  }
  return Array.from(dom.renderSizeGroup.querySelectorAll('input[type="radio"][name="render-size"]'));
};

const getSelectedRenderSize = () => {
  const active = getRenderSizeRadios().find((radio) => radio.checked);
  return active ? active.value : null;
};

const setSelectedRenderSize = (value) => {
  const radios = getRenderSizeRadios();
  if (radios.length === 0) {
    return false;
  }
  let matched = false;
  radios.forEach((radio, index) => {
    const shouldSelect = value ? radio.value === value : index === 0;
    radio.checked = shouldSelect;
    if (shouldSelect) {
      matched = true;
    }
  });
  if (!matched) {
    radios[0].checked = true;
  }
  return matched;
};

const populateRenderSizeOptions = () => {
  if (!dom.renderSizeGroup) {
    return;
  }
  const sizes = PREVIEW_CONFIG.sizes.length > 0 ? PREVIEW_CONFIG.sizes : [PREVIEW_CONFIG.defaultSize];
  dom.renderSizeGroup.innerHTML = "";
  const fragment = document.createDocumentFragment();
  sizes.forEach((size) => {
    if (!size) {
      return;
    }
    const label = document.createElement("label");
    label.className = "render-size-option";
    label.dataset.selected = "false";
    const input = document.createElement("input");
    input.type = "radio";
    input.name = "render-size";
    input.value = size;
    input.setAttribute("aria-label", `Preview size ${size}`);
    const width = parseSizeWidth(size);
    const text = document.createElement("span");
    text.textContent = width ? `${size} (${width}px)` : size;
    label.appendChild(input);
    label.appendChild(text);
    fragment.appendChild(label);
  });
  dom.renderSizeGroup.appendChild(fragment);
  const defaultValue = PREVIEW_CONFIG.defaultSize || sizes[0];
  setSelectedRenderSize(defaultValue);
  highlightSelectedRenderSize();
};

const applyProjectSummary = (project) => {
  if (!project) {
    dom.contextProject.textContent = "None";
    dom.contextCount.textContent = "—";
    dom.contextEarliest.textContent = "—";
    dom.contextLatest.textContent = "—";
    return;
  }
  dom.contextProject.textContent = project.project_id;
  dom.contextCount.textContent = integerFormat.format(project.image_count);
  dom.contextEarliest.textContent = formatDateDisplay(project.earliest_capture);
  dom.contextLatest.textContent = formatDateDisplay(project.latest_capture);
  if (project.earliest_capture) {
    dom.dateFrom.value = isoDateOnly(project.earliest_capture);
  }
  if (project.latest_capture) {
    dom.dateTo.value = isoDateOnly(project.latest_capture);
  }
};

const buildFilterState = () => {
  const filters = {
    date_from: dom.dateFrom.value || "",
    date_to: dom.dateTo.value || "",
    temperature: [],
    humidity: [],
    light_value: [],
    serial_number: [],
    capture_hour: [],
    capture_minute: [],
    capture_weekday: [],
  };
  ALL_FACETS.forEach((facet) => {
    const container = dom.facetLists.get(facet);
    if (!container) {
      filters[facet] = [];
      return;
    }
    const checked = Array.from(container.querySelectorAll('input[type="checkbox"]:checked')).map(
      (input) => input.value,
    );
    filters[facet] = checked;
  });
  return filters;
};

const resetFilters = () => {
  dom.dateFrom.value = "";
  dom.dateTo.value = "";
  dom.facetLists.forEach((container) => {
    if (!container) {
      return;
    }
    Array.from(container.querySelectorAll('input[type="checkbox"]')).forEach((input) => {
      input.checked = false;
    });
  });
  state.filters = buildFilterState();
  state.totalCount = 0;
  state.totalKnown = false;
  state.page = 1;
  state.fullRecords = [];
  state.fullRecordsComplete = false;
  state.fullRecordsPromise = null;
  renderActiveFilters();
  dom.resultsGrid.innerHTML = "";
  dom.resultsEmpty.hidden = false;
  dom.resultsSummary.textContent = "No results yet.";
  dom.resultsMeta.textContent = "";
  dom.pageIndicator.textContent = "Page 1";
  dom.prevPage.disabled = true;
  dom.nextPage.disabled = true;
  updateContextMatches("—");
  updateContextEquipment([]);
  renderTimelines([]);
  if (dom.lightTimelineButton) {
    dom.lightTimelineButton.disabled = true;
  }
  closeTimelineModal();
};

const facetValueLabel = (facet, value) => {
  if (value === null || typeof value === "undefined") {
    return "";
  }
  if (facet === "capture_weekday") {
    const day = Number(value);
    return Number.isFinite(day) ? WEEKDAY_NAMES[day] || `Day ${day}` : value;
  }
  if (facet === "capture_hour") {
    const hour = Number(value);
    return Number.isFinite(hour) ? hour.toString().padStart(2, "0") : value;
  }
  if (facet === "capture_minute") {
    const minute = Number(value);
    return Number.isFinite(minute) ? minute.toString().padStart(2, "0") : value;
  }
  if (facet === "weather_code") {
    const label = WEATHER_CODE_LABEL.get(String(value));
    return label ? `${label} (${value})` : `Code ${value}`;
  }
  if (facet.startsWith("quantized_")) {
    return `${value}`;
  }
  if (facet === "temperature" || facet === "humidity" || facet === "light_value") {
    const num = Number(value);
    return Number.isFinite(num) ? floatFormat.format(num) : value;
  }
  return String(value);
};

const clearFacetSelection = (facet) => {
  const container = dom.facetLists.get(facet);
  if (!container) {
    return;
  }
  Array.from(container.querySelectorAll('input[type="checkbox"]')).forEach((input) => {
    input.checked = false;
  });
  collectFiltersFromUi();
  renderActiveFilters();
};

const populateFacetControls = (facets) => {
  ALL_FACETS.forEach((facet) => {
    const container = dom.facetLists.get(facet);
    if (!container) {
      return;
    }
    const field = container.closest(".field");
    const selectedValues = new Set(state.filters[facet] || []);
    const source = facets && Object.prototype.hasOwnProperty.call(facets, facet) ? facets[facet] : [];
    container.innerHTML = "";
    container.dataset.empty = (!source || source.length === 0).toString();

    const clearButton = document.createElement("button");
    clearButton.type = "button";
    clearButton.className = "facet-clear-inline";
    clearButton.textContent = "Clear";
    clearButton.addEventListener("click", (event) => {
      event.preventDefault();
      clearFacetSelection(facet);
    });
    container.appendChild(clearButton);

    if (!source || source.length === 0) {
      clearButton.disabled = true;
      const empty = document.createElement("div");
      empty.className = "facet-empty";
      empty.textContent = "No values";
      container.appendChild(empty);
      if (field) {
        field.classList.add("facet-disabled");
      }
      return;
    }
    clearButton.disabled = false;
    if (field) {
      field.classList.remove("facet-disabled");
    }
    source.forEach((entry) => {
      let value = entry;
      if (entry && typeof entry === "object" && Object.prototype.hasOwnProperty.call(entry, "value")) {
        value = entry.value;
      }
      let labelText = facetValueLabel(facet, value);
      let titleText;
      if (facet === "capture_weekday") {
        titleText =
          entry && typeof entry === "object" && typeof entry.label === "string"
            ? entry.label
            : labelText;
      } else if (facet === "capture_hour") {
        const hour = Number(value);
        titleText = Number.isFinite(hour) ? `${hour.toString().padStart(2, "0")}:00` : labelText;
      } else if (facet === "capture_minute") {
        const minute = Number(value);
        if (Number.isFinite(minute)) {
          titleText = `${minute} minute${minute === 1 ? "" : "s"}`;
        }
      } else if (facet.startsWith("quantized_")) {
        const suffix = facet.replace("quantized_", "");
        const bitsLabel = suffix.endsWith("bit") ? suffix.replace("bit", "b") : suffix;
        titleText = `${labelText} (${bitsLabel})`;
      }
      const option = document.createElement("label");
      option.className = "facet-option";
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = String(value);
      check.dataset.facet = facet;
      check.checked = selectedValues.has(check.value);
      const text = document.createElement("span");
      text.textContent = labelText;
      option.appendChild(check);
      option.appendChild(text);
      option.title = titleText || labelText;
      container.appendChild(option);
    });
  });
};

const collectFiltersFromUi = () => {
  state.filters = buildFilterState();
};

const renderActiveFilters = () => {
  dom.activeFilters.innerHTML = "";
  const chips = [];
  Object.entries(state.filters).forEach(([key, value]) => {
    if (!value || (Array.isArray(value) && value.length === 0) || (typeof value === "string" && value === "")) {
      return;
    }
    if (Array.isArray(value)) {
      value.forEach((entry) => {
        const chip = document.createElement("span");
        chip.className = "filter-chip";
        chip.dataset.filterKey = key;
        chip.dataset.filterValue = entry;
        chip.innerHTML = `<span>${key}: ${facetValueLabel(key, entry)}</span><button type="button" aria-label="Remove filter">×</button>`;
        chips.push(chip);
      });
    } else {
      const chip = document.createElement("span");
      chip.className = "filter-chip";
      chip.dataset.filterKey = key;
      chip.innerHTML = `<span>${key}: ${value}</span><button type="button" aria-label="Remove filter">×</button>`;
      chips.push(chip);
    }
  });
  if (chips.length === 0) {
    dom.activeFilters.textContent = "No filters applied.";
    return;
  }
  chips.forEach((chip) => dom.activeFilters.appendChild(chip));
};

const removeFilter = (key, value) => {
  if (!Object.prototype.hasOwnProperty.call(state.filters, key)) {
    return;
  }
  if (Array.isArray(state.filters[key])) {
    const container = dom.facetLists.get(key);
    if (container) {
      const checkbox = container.querySelector(`input[type="checkbox"][value="${cssEscape(value)}"]`);
      if (checkbox) {
        checkbox.checked = false;
      }
    }
  } else {
    state.filters[key] = "";
    if (key === "date_from") {
      dom.dateFrom.value = "";
    } else if (key === "date_to") {
      dom.dateTo.value = "";
    }
  }
  collectFiltersFromUi();
  renderActiveFilters();
  state.page = 1;
  scheduleAutoRun();
};

const buildFilterParams = () => {
  const params = new URLSearchParams();
  if (state.filters.date_from) {
    params.set("date_from", state.filters.date_from);
  }
  if (state.filters.date_to) {
    params.set("date_to", state.filters.date_to);
  }
  ALL_FACETS.forEach((facet) => {
    const values = state.filters[facet];
    if (Array.isArray(values)) {
      values.forEach((entry) => {
        params.append(facet, entry);
      });
    }
  });
  return params;
};

const buildFilterPayload = () => {
  const payload = {};
  if (state.filters.date_from) {
    payload.date_from = state.filters.date_from;
  }
  if (state.filters.date_to) {
    payload.date_to = state.filters.date_to;
  }

  ALL_FACETS.forEach((facet) => {
    const values = state.filters[facet];
    if (!Array.isArray(values) || values.length === 0) {
      return;
    }
    if (NUMERIC_FILTERS.has(facet)) {
      const numericValues = values
        .map((entry) => {
          const numeric = Number(entry);
          return Number.isFinite(numeric) ? numeric : null;
        })
        .filter((entry) => entry !== null);
      if (numericValues.length > 0) {
        payload[facet] = numericValues;
      }
    } else {
      payload[facet] = values.slice();
    }
  });
  return payload;
};

const buildQueryParams = (limit = state.limit, offset = (state.page - 1) * state.limit) => {
  const params = buildFilterParams();
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  return params;
};

const getTotalPages = () => {
  if (!state.limit || state.limit <= 0) {
    return null;
  }
  if (!state.totalKnown) {
    return null;
  }
  const total = Math.max(0, Number(state.totalCount) || 0);
  return Math.max(1, Math.ceil(total / state.limit));
};

const updatePaginationControls = () => {
  const totalPages = getTotalPages();
  if (dom.pageIndicator) {
    if (totalPages !== null) {
      dom.pageIndicator.textContent = `Page ${integerFormat.format(state.page)} of ${integerFormat.format(totalPages)}`;
    } else if (state.hasMore) {
      dom.pageIndicator.textContent = `Page ${integerFormat.format(state.page)} of …`;
    } else {
      dom.pageIndicator.textContent = `Page ${integerFormat.format(state.page)}`;
    }
  }
  const disablePrev = state.page <= 1 || state.loading;
  const atLastKnown = totalPages !== null && state.page >= totalPages;
  const atLastUnknown = totalPages === null && !state.hasMore;
  const disableNext = state.loading || atLastKnown || atLastUnknown;
  if (dom.prevPage) {
    dom.prevPage.disabled = disablePrev;
  }
  if (dom.nextPage) {
    dom.nextPage.disabled = disableNext;
  }
  if (dom.firstPage) {
    dom.firstPage.disabled = disablePrev;
  }
  if (dom.lastPage) {
    dom.lastPage.disabled = state.loading || totalPages === null || atLastKnown;
  }
  if (dom.pageJumpInput) {
    dom.pageJumpInput.value = String(state.page);
    if (totalPages !== null) {
      dom.pageJumpInput.max = String(totalPages);
    } else {
      dom.pageJumpInput.removeAttribute("max");
    }
  }
};

const buildPreviewSegments = (projectId, size) => {
  const segments = [projectId];
  PREVIEW_CONFIG.prefixParts.forEach((part) => segments.push(part));
  segments.push(size);
  return segments;
};

const computeCaptureSubpath = (record) => {
  const ts = record && record.capture_timestamp;
  if (!ts) {
    return "";
  }
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const year = date.getUTCFullYear();
  const month = `${date.getUTCMonth() + 1}`.padStart(2, "0");
  const day = `${date.getUTCDate()}`.padStart(2, "0");
  return `${year}/${year}-${month}-${day}`;
};

const joinUrlParts = (...parts) => {
  return parts
    .filter((part) => part !== null && part !== undefined && part !== "")
    .map((part, index) => {
      if (index === 0) {
        return String(part).replace(/\/+$/, "");
      }
      return String(part).replace(/^\/+/, "").replace(/\/+$/, "");
    })
    .join("/");
};

const quoteShellArg = (value) => {
  const str = String(value ?? "").trim();
  if (str === "") {
    return "''";
  }
  if (!/[\s"'\\$`()]/.test(str)) {
    return str;
  }
  return `'${str.replace(/'/g, "'\\''")}'`;
};

const buildPreviewUrl = (record, size) => {
  if (!record || !state.projectId) {
    return "";
  }
  const fileName = record.file_name || (record.metadata && record.metadata.exif && record.metadata.exif.FileName);
  if (!fileName) {
    return "";
  }
  const safeProject = encodeURIComponent(state.projectId.replace(/^\/+/, ""));
  const subpath = computeCaptureSubpath(record)
    .split("/")
    .filter(Boolean)
    .map((segment) => encodeURIComponent(segment))
    .join("/");
  const pieces = buildPreviewSegments(safeProject, encodeURIComponent(size || PREVIEW_CONFIG.defaultSize));
  if (subpath) {
    pieces.push(subpath);
  }
  pieces.push(encodeURIComponent(fileName));
  return joinUrlParts(PREVIEW_CONFIG.base, ...pieces);
};

const buildPreviewSrcset = (record) => {
  return buildPreviewSrcsetFromCandidates(buildPreviewCandidates(record));
};

const resolveWeatherIcon = (code) => {
  const numeric = Number(code);
  if (!Number.isFinite(numeric)) {
    return null;
  }
  const entry = WEATHER_ICON_MAP.find((item) => item.codes.includes(numeric));
  if (!entry) {
    return null;
  }
  return {
    path: joinUrlParts("/assets/weather-icons", entry.icon),
    label: entry.label,
  };
};

const deriveDisplayName = (record, index) => {
  const sources = [
    record.file_name,
    record.metadata?.original_file,
    record.metadata?.exif?.FileName,
    record.metadata?.exif_meta?.FileName,
  ];
  const filename = sources
    .map((value) => stripExtension(value || "").trim())
    .find((value) => value.length > 0);
  if (filename) {
    return filename;
  }
  const captureLabel = formatDateTime(record.capture_timestamp);
  if (captureLabel && captureLabel !== "—") {
    return captureLabel;
  }
  if (Number.isFinite(index)) {
    return `Capture ${Number(index) + 1}`;
  }
  return "Untitled";
};

const renderResultCard = (record, index) => {
  const card = document.createElement("article");
  card.className = "result-card";
  card.setAttribute("role", "listitem");
  card.dataset.index = String(index);
  const previewCandidates = buildPreviewCandidates(record);
  const displayUrl = previewCandidates[0]?.url || buildPreviewUrl(record, PREVIEW_CONFIG.defaultSize);
  const thumbUrl = buildPreviewUrl(record, PREVIEW_CONFIG.thumbSize);
  const nameLabel = deriveDisplayName(record, index);

  const thumbWrap = document.createElement("div");
  thumbWrap.className = "result-thumb";
  const img = document.createElement("img");
  img.loading = "lazy";
  img.alt = nameLabel || "Image preview";
  const primaryUrl = displayUrl || thumbUrl;
  if (primaryUrl) {
    img.src = primaryUrl;
  }
  if (previewCandidates.length > 0) {
    const primaryIndex = previewCandidates.findIndex((item) => item.url === primaryUrl);
    const srcSet = buildPreviewSrcsetFromCandidates(previewCandidates);
    if (srcSet) {
      img.srcset = srcSet;
    }
    attachPreviewFallback(img, previewCandidates, primaryIndex >= 0 ? primaryIndex : 0);
  }
  thumbWrap.appendChild(img);
  const iconInfo = resolveWeatherIcon(record.weather_code);
  if (iconInfo) {
    const overlay = document.createElement("div");
    overlay.className = "result-weather";
    const overlayImg = document.createElement("img");
    overlayImg.src = iconInfo.path;
    overlayImg.alt = iconInfo.label;
    overlay.appendChild(overlayImg);
    thumbWrap.appendChild(overlay);
  }
  card.appendChild(thumbWrap);

  const label = document.createElement("div");
  label.className = "result-label";
  label.textContent = nameLabel;
  card.appendChild(label);

  const meta = document.createElement("div");
  meta.className = "result-meta";
  const ev = record.light_value;
  const temperature = record.temperature_c;
  const humidity = record.humidity_percent;
  const timestamp = formatDateTime(record.capture_timestamp);
  if (typeof ev !== "undefined" && ev !== null) {
    const span = document.createElement("span");
    span.textContent = `${evFormat.format(ev)} EV`;
    meta.appendChild(span);
  }
  if (typeof temperature !== "undefined" && temperature !== null) {
    const span = document.createElement("span");
    span.textContent = `${floatFormat.format(temperature)} °C`;
    meta.appendChild(span);
  }
  if (typeof humidity !== "undefined" && humidity !== null) {
    const span = document.createElement("span");
    span.textContent = `${floatFormat.format(humidity)} %`;
    meta.appendChild(span);
  }
  if (iconInfo) {
    const span = document.createElement("span");
    span.className = "weather-label";
    span.textContent = iconInfo.label;
    meta.appendChild(span);
  }
  const timeSpan = document.createElement("span");
  timeSpan.textContent = timestamp;
  meta.appendChild(timeSpan);
  card.appendChild(meta);
  return card;
};

const renderResults = () => {
  dom.resultsGrid.innerHTML = "";
  if (state.results.length === 0) {
    dom.resultsEmpty.hidden = false;
    dom.resultsSummary.textContent = "No matches for this filter set.";
    if (state.totalCount > 0) {
      const totalLabel = state.totalKnown
        ? integerFormat.format(state.totalCount)
        : `${integerFormat.format(state.totalCount)}+`;
      dom.resultsMeta.textContent = `${totalLabel} results total`;
    } else {
      dom.resultsMeta.textContent = "";
    }
    return;
  }
  dom.resultsEmpty.hidden = true;
  state.results.forEach((record, index) => {
    const card = renderResultCard(record, index);
    dom.resultsGrid.appendChild(card);
  });

  const offset = (state.page - 1) * state.limit;
  const start = offset + 1;
  const end = offset + state.results.length;
  if (state.totalCount) {
    const totalLabel = state.totalKnown
      ? integerFormat.format(state.totalCount)
      : `${integerFormat.format(state.totalCount)}+`;
    dom.resultsSummary.textContent = `Showing ${start}–${end} of ${totalLabel}`;
  } else {
    dom.resultsSummary.textContent = `Showing ${start}–${end}`;
  }
  if (state.projectSummary) {
    dom.resultsMeta.textContent = `${state.projectSummary.project_id} • ${integerFormat.format(
      state.projectSummary.image_count,
    )} images total`;
  } else {
    dom.resultsMeta.textContent = "";
  }
};

const loadResults = async () => {
  if (!state.projectId) {
    setStatus("Choose a project before running a query.", "idle");
    return;
  }
  cancelAutoRun();
  state.fullRecords = [];
  state.fullRecordsComplete = false;
  state.fullRecordsPromise = null;
  if (dom.lightTimelineButton) {
    dom.lightTimelineButton.disabled = true;
  }
  renderTimelines([]);
  collectFiltersFromUi();
  renderActiveFilters();
  setStatus("Fetching results…", "busy");
  state.loading = true;
  updatePaginationControls();
  const params = buildQueryParams();
  const url = buildApiUrl(`/projects/${encodeURIComponent(state.projectId)}/images`, params);
  const token = ++state.requestToken;
  try {
    const data = await safeFetchJson(url);
    if (token !== state.requestToken) {
      return;
    }
    state.results = Array.isArray(data.data) ? data.data : [];
    const pageCount = Array.isArray(data.data) ? data.data.length : 0;
    const reportedCount = Number.isFinite(Number(data.count)) ? Number(data.count) : pageCount;
    const totalCandidates = [data.total, data.total_count, data.total_results, data.meta?.total, data.remaining_total]
      .map((value) => {
        const numeric = Number(value);
        return Number.isFinite(numeric) && numeric > 0 ? numeric : null;
      })
      .filter((value) => value !== null);
    const resolvedTotal = totalCandidates.length > 0 ? totalCandidates[0] : null;
    state.lastCount = reportedCount;
    const consumed = (state.page - 1) * state.limit + pageCount;
    if (resolvedTotal !== null) {
      state.totalCount = resolvedTotal;
      state.hasMore = consumed < resolvedTotal;
      state.totalKnown = true;
    } else if (Number.isFinite(Number(data.remaining))) {
      const remaining = Number(data.remaining);
      state.totalCount = consumed + Math.max(remaining, 0);
      state.hasMore = remaining > 0;
      state.totalKnown = true;
    } else if (data.has_more === true) {
      state.totalCount = consumed;
      state.hasMore = true;
      state.totalKnown = false;
    } else {
      state.totalCount = consumed;
      state.hasMore = reportedCount === state.limit;
      state.totalKnown = !state.hasMore;
    }
    state.fullRecords = state.results.slice();
    state.fullRecordsComplete = !state.hasMore;
    updateContextEquipment(state.results);
    renderResults();
    renderTimelines(state.fullRecords);
    updatePaginationControls();
    if (state.results.length === 0) {
      setStatus("No images matched the current filters.", "idle");
    } else {
      setStatus(`Fetched ${state.results.length} records.`, "idle");
    }
    let matchesLabel = "—";
    if (state.totalCount > 0) {
      matchesLabel = state.totalKnown
        ? integerFormat.format(state.totalCount)
        : `${integerFormat.format(state.totalCount)}+`;
    } else if (state.results.length > 0) {
      matchesLabel = integerFormat.format(state.results.length);
    } else {
      matchesLabel = "0";
    }
    updateContextMatches(matchesLabel);
    if (dom.lightTimelineButton) {
      const enableFullPlot = state.results.length > 0;
      dom.lightTimelineButton.disabled = !enableFullPlot;
    }
    if (!state.fullRecordsComplete && state.results.length > 0) {
      beginFullTimelineLoad(token).catch(() => {});
    }
    scheduleRenderStatsUpdate();
  } catch (error) {
    console.error(error);
    dom.resultsGrid.innerHTML = "";
    dom.resultsEmpty.hidden = false;
    dom.resultsSummary.textContent = "Unable to load results.";
    dom.resultsMeta.textContent = "";
    setStatus(`Failed to load results: ${error.message}`, "error");
    updateContextMatches("—");
    updateContextEquipment([]);
    renderTimelines([]);
    if (dom.lightTimelineButton) {
      dom.lightTimelineButton.disabled = true;
    }
    state.fullRecords = [];
    state.fullRecordsComplete = false;
    state.fullRecordsPromise = null;
    closeTimelineModal();
    scheduleRenderStatsUpdate();
  } finally {
    state.loading = false;
    updatePaginationControls();
  }
};

const fetchFacets = async (projectId) => {
  setStatus("Loading facets…", "busy");
  try {
    const url = buildApiUrl(`/projects/${encodeURIComponent(projectId)}/facets`);
    const data = await safeFetchJson(url);
    state.facets = data || {};
    populateFacetControls(state.facets);
    collectFiltersFromUi();
    renderActiveFilters();
    setStatus("Facets ready.", "idle");
    dom.contextStatus.textContent = "Pick filters and run the query when ready.";
  } catch (error) {
    console.error(error);
    state.facets = {};
    populateFacetControls({});
    collectFiltersFromUi();
    renderActiveFilters();
    setStatus(`Failed to load facets: ${error.message}`, "error");
  }
};

const selectProject = async (projectId, options = {}) => {
  if (!projectId) {
    if (dom.renderVideoButton) {
      dom.renderVideoButton.disabled = true;
    }
    clearRenderStats("Select a project to view render stats.");
    state.savedQueries = [];
    renderSavedQueries();
    setSaveQueryStatus("Select a project to load saved queries.", "info");
    return;
  }
  const { autoLoad = true, preserveFilters = false } = options;
  cancelAutoRun();
  state.projectId = projectId;
  state.page = 1;
  state.results = [];
  state.hasMore = false;
  state.projectSummary = state.projectMap.get(projectId) || null;
  if (dom.projectSelect && dom.projectSelect.value !== projectId) {
    dom.projectSelect.value = projectId;
  }
  if (!preserveFilters) {
    resetFilters();
  }
  if (dom.renderVideoButton) {
    dom.renderVideoButton.disabled = false;
  }
  applyProjectSummary(state.projectSummary);
  await fetchFacets(projectId);
  await fetchSavedQueriesFromServer(projectId);
  if (autoLoad) {
    setActiveTab("tab-results", { force: true });
    await loadResults();
  } else {
    scheduleAutoRun();
  }
  scheduleRenderStatsUpdate();
};

const navigateToPage = async (page) => {
  if (state.loading) {
    return;
  }
  if (!Number.isFinite(page)) {
    return;
  }
  let target = Math.max(1, Math.floor(page));
  const totalPages = getTotalPages();
  if (totalPages !== null) {
    target = Math.min(totalPages, target);
  } else if (target > state.page && !state.hasMore) {
    if (dom.pageJumpInput) {
      dom.pageJumpInput.value = String(state.page);
    }
    return;
  }
  if (target === state.page) {
    if (dom.pageJumpInput) {
      dom.pageJumpInput.value = String(state.page);
    }
    return;
  }
  state.page = target;
  if (dom.pageJumpInput) {
    dom.pageJumpInput.value = String(target);
  }
  await loadResults();
};

const paginate = async (direction) => {
  if (state.loading) {
    return;
  }
  await navigateToPage(state.page + direction);
};

const downloadExport = (format) => {
  if (!state.projectId) {
    setStatus("Select a project before exporting.", "error");
    return;
  }
  const params = buildQueryParams();
  params.set("format", format);
  const url = buildApiUrl(`/projects/${encodeURIComponent(state.projectId)}/images`, params);
  const link = document.createElement("a");
  link.href = url;
  link.rel = "noopener";
  link.target = "_blank";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

const setRenderStatsMessage = (message) => {
  if (dom.renderStatsMessage) {
    dom.renderStatsMessage.textContent = message;
  }
};

const highlightSelectedRenderSize = () => {
  const currentSize = getSelectedRenderSize();
  if (dom.renderStatsTableBody) {
    Array.from(dom.renderStatsTableBody.querySelectorAll("tr")).forEach((row) => {
      const rowSize = row.dataset.size;
      row.classList.toggle("is-selected", !!currentSize && rowSize === currentSize);
    });
  }
  getRenderSizeRadios().forEach((radio) => {
    const label = radio.closest(".render-size-option");
    if (!label) {
      return;
    }
    label.dataset.selected = radio.checked ? "true" : "false";
  });
};

const updateRenderButtonLabel = () => {
  if (!dom.renderVideoButton) {
    return;
  }
  const mode = dom.renderOutputMode?.value || "mpg";
  if (mode === "mpg") {
    dom.renderVideoButton.textContent = "Render MPG";
  } else if (mode === "image_sequence") {
    dom.renderVideoButton.textContent = "Render Image ZIP";
  } else {
    dom.renderVideoButton.textContent = "Render Bundle";
  }
};

const syncOverlayControls = () => {
  const enabled = Boolean(dom.renderOverlayToggle?.checked);
  if (dom.renderOverlayOptions) {
    dom.renderOverlayOptions.hidden = !enabled;
  }
  if (dom.renderOverlayBackgroundColor && dom.renderOverlayTransparent) {
    dom.renderOverlayBackgroundColor.disabled = Boolean(dom.renderOverlayTransparent.checked);
  }
};

const ENCODER_LITE_DEFAULTS = {
  input: "rendered.mpg",
  output: "output.mp4",
  codec: "libx264",
  preset: "fast",
  crf: 22,
  audio: "aac",
};

const ENCODER_LITE_CODEC_CONFIG = {
  libx264: { preset: true, crf: true, extras: [] },
  libx265: { preset: true, crf: true, extras: [] },
  "libvpx-vp9": { preset: false, crf: true, extras: ["-b:v", "0"] },
  "libaom-av1": { preset: false, crf: true, extras: ["-b:v", "0"] },
  copy: { preset: false, crf: false, extras: [] },
};

const sanitizeEncoderLiteText = (value, fallback) => {
  const str = typeof value === "string" ? value.trim() : String(value ?? "");
  return str !== "" ? str : fallback;
};

const getEncoderLiteValues = () => {
  const input = sanitizeEncoderLiteText(dom.encoderLiteInput?.value ?? "", ENCODER_LITE_DEFAULTS.input);
  if (dom.encoderLiteInput && dom.encoderLiteInput.value !== input) {
    dom.encoderLiteInput.value = input;
  }
  const output = sanitizeEncoderLiteText(dom.encoderLiteOutput?.value ?? "", ENCODER_LITE_DEFAULTS.output);
  if (dom.encoderLiteOutput && dom.encoderLiteOutput.value !== output) {
    dom.encoderLiteOutput.value = output;
  }
  const codec = dom.encoderLiteCodec?.value || ENCODER_LITE_DEFAULTS.codec;
  const preset = dom.encoderLitePreset?.value || ENCODER_LITE_DEFAULTS.preset;
  let crfValue = Number(dom.encoderLiteCrf?.value ?? ENCODER_LITE_DEFAULTS.crf);
  if (!Number.isFinite(crfValue)) {
    crfValue = ENCODER_LITE_DEFAULTS.crf;
  }
  crfValue = Math.min(51, Math.max(0, Math.round(crfValue)));
  if (dom.encoderLiteCrf && dom.encoderLiteCrf.value !== String(crfValue)) {
    dom.encoderLiteCrf.value = String(crfValue);
  }
  const audio = dom.encoderLiteAudio?.value || ENCODER_LITE_DEFAULTS.audio;
  return {
    input,
    output,
    codec,
    preset,
    crf: crfValue,
    audio,
  };
};

const updateEncoderLiteFieldState = (codecConfig) => {
  const presetField = dom.encoderLitePreset?.closest(".encoder-lite-field");
  if (dom.encoderLitePreset) {
    dom.encoderLitePreset.disabled = !codecConfig.preset;
    if (presetField) {
      presetField.classList.toggle("is-disabled", !codecConfig.preset);
    }
  }
  const crfField = dom.encoderLiteCrf?.closest(".encoder-lite-field");
  if (dom.encoderLiteCrf) {
    dom.encoderLiteCrf.disabled = !codecConfig.crf;
    if (crfField) {
      crfField.classList.toggle("is-disabled", !codecConfig.crf);
    }
  }
};

const buildEncoderLiteCommand = (values) => {
  const config = ENCODER_LITE_CODEC_CONFIG[values.codec] || ENCODER_LITE_CODEC_CONFIG[ENCODER_LITE_DEFAULTS.codec];
  const parts = ["ffmpeg", "-i", quoteShellArg(values.input)];
  if (Array.isArray(config.extras) && config.extras.length > 0) {
    parts.push(...config.extras);
  }
  if (values.codec === "copy") {
    parts.push("-c:v", "copy");
  } else {
    parts.push("-c:v", values.codec);
    if (config.preset && values.preset) {
      parts.push("-preset", values.preset);
    }
    if (config.crf) {
      parts.push("-crf", String(values.crf));
    }
  }
  if (values.audio === "copy") {
    parts.push("-c:a", "copy");
  } else {
    parts.push("-c:a", values.audio);
  }
  parts.push(quoteShellArg(values.output));
  return parts.join(" ");
};

const updateEncoderLitePreview = () => {
  if (!dom.encoderLiteCommand) {
    return;
  }
  const values = getEncoderLiteValues();
  const config = ENCODER_LITE_CODEC_CONFIG[values.codec] || ENCODER_LITE_CODEC_CONFIG[ENCODER_LITE_DEFAULTS.codec];
  updateEncoderLiteFieldState(config);
  const command = buildEncoderLiteCommand(values);
  dom.encoderLiteCommand.textContent = command;
};

const handleEncoderLiteCopy = async () => {
  if (!dom.encoderLiteCommand || !dom.encoderLiteCopy) {
    return;
  }
  const command = dom.encoderLiteCommand.textContent || "";
  if (!command) {
    return;
  }
  const originalLabel = dom.encoderLiteCopy.textContent;
  try {
    await navigator.clipboard.writeText(command);
    dom.encoderLiteCopy.classList.add("is-success");
    dom.encoderLiteCopy.textContent = "Copied!";
    window.setTimeout(() => {
      dom.encoderLiteCopy.classList.remove("is-success");
      dom.encoderLiteCopy.textContent = originalLabel;
    }, 1600);
  } catch (error) {
    dom.encoderLiteCopy.classList.remove("is-success");
    dom.encoderLiteCopy.textContent = originalLabel;
    console.error("Failed to copy command", error);
    setStatus(`Copy failed: ${error.message}`, "error");
  }
};

const initializeEncoderLite = () => {
  if (!dom.encoderLiteCommand) {
    return;
  }
  if (dom.encoderLiteInput && !dom.encoderLiteInput.value) {
    dom.encoderLiteInput.value = ENCODER_LITE_DEFAULTS.input;
  }
  if (dom.encoderLiteOutput && !dom.encoderLiteOutput.value) {
    dom.encoderLiteOutput.value = ENCODER_LITE_DEFAULTS.output;
  }
  if (dom.encoderLiteCodec) {
    dom.encoderLiteCodec.value = ENCODER_LITE_DEFAULTS.codec;
  }
  if (dom.encoderLitePreset) {
    dom.encoderLitePreset.value = ENCODER_LITE_DEFAULTS.preset;
  }
  if (dom.encoderLiteCrf) {
    dom.encoderLiteCrf.value = String(ENCODER_LITE_DEFAULTS.crf);
  }
  if (dom.encoderLiteAudio) {
    dom.encoderLiteAudio.value = ENCODER_LITE_DEFAULTS.audio;
  }
  const controls = [
    dom.encoderLiteInput,
    dom.encoderLiteOutput,
    dom.encoderLiteCodec,
    dom.encoderLitePreset,
    dom.encoderLiteCrf,
    dom.encoderLiteAudio,
  ].filter(Boolean);
  controls.forEach((control) => {
    const eventName = control.tagName === "SELECT" ? "change" : "input";
    control.addEventListener(eventName, () => {
      updateEncoderLitePreview();
    });
  });
  if (dom.encoderLiteCopy) {
    dom.encoderLiteCopy.addEventListener("click", () => {
      void handleEncoderLiteCopy();
    });
  }
  updateEncoderLitePreview();
};

const updateRenderStatsTable = (sizes) => {
  if (!dom.renderStatsTableBody) {
    return;
  }
  dom.renderStatsTableBody.innerHTML = "";
  sizes.forEach((item) => {
    const row = document.createElement("tr");
    row.dataset.size = item.size;
    const sizeCell = document.createElement("td");
    const width = parseSizeWidth(item.size);
    sizeCell.textContent = width ? `${item.size} (${width}px)` : item.size;
    const framesCell = document.createElement("td");
    framesCell.textContent = integerFormat.format(item.frames);
    const missingCell = document.createElement("td");
    missingCell.textContent = integerFormat.format(item.missing);
    row.appendChild(sizeCell);
    row.appendChild(framesCell);
    row.appendChild(missingCell);
    dom.renderStatsTableBody.appendChild(row);
  });
  highlightSelectedRenderSize();
};

const applyRenderStats = (stats) => {
  state.renderStats = {
    loading: false,
    total: stats.total_records,
    sizes: stats.sizes || [],
  };
  state.renderStatsDirty = false;
  if (dom.renderTotalFrames) {
    dom.renderTotalFrames.textContent = integerFormat.format(stats.total_records || 0);
  }
  if (!stats.total_records) {
    setRenderStatsMessage("No records match the current filters.");
  } else {
    const missingTotal = state.renderStats.sizes.reduce((total, item) => total + (item.missing || 0), 0);
    setRenderStatsMessage(
      missingTotal > 0 ? `${integerFormat.format(missingTotal)} frames are missing for some sizes.` : "",
    );
  }
  const selectedSize = getSelectedRenderSize();
  if (selectedSize && !state.renderStats.sizes.some((item) => item.size === selectedSize)) {
    // Selection no longer valid (e.g. size removed); fall back to first option.
    const fallback = state.renderStats.sizes[0]?.size;
    if (fallback) {
      setSelectedRenderSize(fallback);
      highlightSelectedRenderSize();
    }
  }
  if (dom.renderVideoButton) {
    const currentSize = getSelectedRenderSize();
    const selectedDetail = currentSize ? state.renderStats.sizes.find((item) => item.size === currentSize) : null;
    const hasFramesForSize = selectedDetail ? selectedDetail.frames > 0 : state.renderStats.total > 0;
    dom.renderVideoButton.disabled = !state.projectId || !hasFramesForSize;
  }
  updateRenderStatsTable(state.renderStats.sizes);
};

const clearRenderStats = (message) => {
  state.renderStats = {
    loading: false,
    total: 0,
    sizes: [],
  };
  state.renderStatsDirty = false;
  if (dom.renderTotalFrames) {
    dom.renderTotalFrames.textContent = "—";
  }
  if (dom.renderStatsTableBody) {
    dom.renderStatsTableBody.innerHTML = "";
  }
  setRenderStatsMessage(message || "");
  if (dom.renderVideoButton) {
    dom.renderVideoButton.disabled = true;
  }
};

const fetchRenderStats = async () => {
  if (!state.projectId) {
    clearRenderStats("Select a project to view render stats.");
    return;
  }
  if (state.activeTab !== "tab-render") {
    state.renderStatsDirty = true;
    return;
  }
  const payloadFilters = buildFilterPayload();
  const activeSize =
    getSelectedRenderSize() || PREVIEW_CONFIG.defaultSize || PREVIEW_CONFIG.thumbSize || PREVIEW_CONFIG.sizes[0] || "0320";
  if (!getSelectedRenderSize()) {
    setSelectedRenderSize(activeSize);
    highlightSelectedRenderSize();
  }
  const payload = {
    size: getSelectedRenderSize() || activeSize,
  };
  if (Object.keys(payloadFilters).length > 0) {
    payload.filters = payloadFilters;
  }
  const requestId = (state.renderStatsRequestId = state.renderStatsRequestId + 1);
  state.renderStats.loading = true;
  setRenderStatsMessage("Counting frames…");
  if (dom.renderVideoButton) {
    dom.renderVideoButton.disabled = true;
  }
  try {
    const response = await fetch(
      buildApiUrl(`/projects/${encodeURIComponent(state.projectId)}/render/info`),
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      },
    );
    if (!response.ok) {
      const errorMessage = await readErrorResponse(response);
      throw new Error(errorMessage);
    }
    const data = await response.json();
    if (requestId !== state.renderStatsRequestId) {
      return;
    }
    applyRenderStats(data);
  } catch (error) {
    console.error(error);
    if (requestId === state.renderStatsRequestId) {
      clearRenderStats(error.message || "Failed to fetch render stats.");
    }
  }
};

const scheduleRenderStatsUpdate = (immediate = false) => {
  if (renderStatsTimer) {
    window.clearTimeout(renderStatsTimer);
    renderStatsTimer = null;
  }
  const renderTabActive = state.activeTab === "tab-render";
  if (!renderTabActive) {
    state.renderStatsDirty = true;
    return;
  }
  if (immediate) {
    state.renderStatsDirty = false;
    void fetchRenderStats();
    return;
  }
  renderStatsTimer = window.setTimeout(() => {
    renderStatsTimer = null;
    state.renderStatsDirty = false;
    void fetchRenderStats();
  }, RENDER_STATS_DELAY);
};

const ensureRenderTabReady = () => {
  if (!state.projectId) {
    clearRenderStats("Select a project to view render stats.");
    if (dom.renderVideoButton) {
      dom.renderVideoButton.disabled = true;
    }
    return;
  }
  if (state.renderStatsDirty || !state.renderStats.total) {
    scheduleRenderStatsUpdate(true);
  } else {
    scheduleRenderStatsUpdate(true);
  }
};

const renderVideo = async () => {
  if (!state.projectId) {
    setStatus("Select a project before rendering.", "error");
    return;
  }
  if (!dom.renderVideoButton) {
    return;
  }
  collectFiltersFromUi();
  syncOverlayControls();
  updateRenderButtonLabel();
  let size =
    getSelectedRenderSize() || PREVIEW_CONFIG.defaultSize || PREVIEW_CONFIG.thumbSize || PREVIEW_CONFIG.sizes[0] || "0320";
  if (!getSelectedRenderSize()) {
    setSelectedRenderSize(size);
    highlightSelectedRenderSize();
  }
  size = getSelectedRenderSize() || size;
  const filtersPayload = buildFilterPayload();
  let fps = 12;
  if (dom.renderFpsInput) {
    const parsed = Number(dom.renderFpsInput.value);
    if (Number.isFinite(parsed) && parsed > 0) {
      fps = Math.min(120, Math.max(1, parsed));
      dom.renderFpsInput.value = String(Math.round(fps));
    } else {
      fps = 12;
      dom.renderFpsInput.value = "12";
    }
  }
  const payload = {
    size,
    fps,
  };
  const outputMode = dom.renderOutputMode?.value || "mpg";
  payload.output = outputMode;
  if (Object.keys(filtersPayload).length > 0) {
    payload.filters = filtersPayload;
  }
  if (dom.renderOverlayToggle?.checked) {
    const rawFont = Number(dom.renderOverlayFontSize?.value);
    const fontSize = Number.isFinite(rawFont) && rawFont > 0 ? Math.max(10, Math.min(96, Math.round(rawFont))) : 20;
    if (dom.renderOverlayFontSize) {
      dom.renderOverlayFontSize.value = String(fontSize);
    }
    const textColor = (dom.renderOverlayTextColor?.value || "#ffffff").toUpperCase();
    const backgroundColor = (dom.renderOverlayBackgroundColor?.value || "#000000").toUpperCase();
    const transparent = Boolean(dom.renderOverlayTransparent?.checked);
    payload.overlay = {
      enabled: true,
      font_size: fontSize,
      text_color: textColor,
      background_color: backgroundColor,
      background_opacity: transparent ? 0 : 0.6,
    };
  }

  dom.renderVideoButton.disabled = true;
  const originalLabel = dom.renderVideoButton.textContent;
  dom.renderVideoButton.textContent = "Rendering…";
  const renderDescriptor =
    outputMode === "mpg" ? "MPG" : outputMode === "image_sequence" ? "image ZIP" : "bundle";
  setStatus(`Rendering ${renderDescriptor}…`, "busy");
  try {
    const response = await fetch(
      buildApiUrl(`/projects/${encodeURIComponent(state.projectId)}/render`),
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      },
    );
    if (!response.ok) {
      let errorMessage = await readErrorResponse(response);
      if (response.status === 404) {
        errorMessage =
          errorMessage && errorMessage !== "Not Found"
            ? errorMessage
            : "No preview frames found for this project/size. Ensure 20SCL previews are synced.";
      }
      throw new Error(errorMessage);
    }
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = disposition.match(/filename="?([^";]+)"?/i);
    const fallbackExtension = outputMode === "mpg" ? "mpg" : "zip";
    const fallbackName = `${state.projectId}_${size}.${fallbackExtension}`;
    const filename = match ? match[1] : fallbackName;
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    const serverMode = response.headers.get("X-Render-Mode") || outputMode;
    const prettyMode = serverMode === "mpg" ? "MPG" : serverMode === "image_sequence" ? "image ZIP" : "bundle";
    const logPath = response.headers.get("X-Render-Log");
    const logPersisted = response.headers.get("X-Render-Log-Persisted");
    if (logPath) {
      const persisted = logPersisted !== "false";
      console.info("Render CSV logged to:", logPath, persisted ? "" : "(temporary)");
      const detail = persisted ? logPath : `${logPath} (temporary)`;
      if (!persisted) {
        console.warn("Render log stored in temporary directory; persist manually if needed.");
      }
      setStatus(`${prettyMode} ready (${filename}). CSV saved to ${detail}`, "idle");
    } else {
      setStatus(`${prettyMode} ready (${filename})`, "idle");
    }
  } catch (error) {
    console.error(error);
    setStatus(`Failed to render ${renderDescriptor}: ${error.message}`, "error");
  } finally {
    dom.renderVideoButton.disabled = false;
    dom.renderVideoButton.textContent = originalLabel;
    updateRenderButtonLabel();
    scheduleRenderStatsUpdate();
  }
};

const setSaveQueryStatus = (message, mode = "info") => {
  if (!dom.saveQueryStatus) {
    return;
  }
  dom.saveQueryStatus.textContent = message;
  dom.saveQueryStatus.dataset.mode = mode;
};

const renderSavedQueries = () => {
  if (!dom.savedQueriesList) {
    return;
  }
  dom.savedQueriesList.innerHTML = "";
  if (!state.savedQueries.length) {
    const empty = document.createElement("p");
    empty.className = "text-muted";
    empty.textContent = "No saved queries yet.";
    dom.savedQueriesList.appendChild(empty);
    return;
  }
  state.savedQueries
    .slice()
    .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))
    .forEach((query) => {
      const item = document.createElement("article");
      item.className = "saved-query-item";
      const header = document.createElement("header");
      const title = document.createElement("h4");
      title.textContent = query.name;
      const projectTag = document.createElement("span");
      projectTag.className = "text-muted";
      projectTag.textContent = query.project_id;
      header.appendChild(title);
      header.appendChild(projectTag);
      item.appendChild(header);
      if (query.description) {
        const desc = document.createElement("p");
        desc.className = "text-muted";
        desc.textContent = query.description;
        item.appendChild(desc);
      }
      const actions = document.createElement("div");
      actions.className = "saved-query-actions";
      const loadButton = document.createElement("button");
      loadButton.className = "primary";
      loadButton.type = "button";
      loadButton.textContent = "Load";
      loadButton.addEventListener("click", () => {
        void applySavedQuery(query);
      });
      const deleteButton = document.createElement("button");
      deleteButton.className = "secondary";
      deleteButton.type = "button";
      deleteButton.textContent = "Delete";
      deleteButton.addEventListener("click", async () => {
        if (!state.projectId) {
          setSaveQueryStatus("Select a project before deleting a query.", "error");
          return;
        }
        try {
          await deleteQueryFromServer(state.projectId, query.id);
          state.savedQueries = state.savedQueries.filter((item) => item.id !== query.id);
          renderSavedQueries();
          setSaveQueryStatus(`Deleted query "${query.name}".`, "success");
        } catch (error) {
          console.error("Failed to delete saved query", error);
          setSaveQueryStatus(`Failed to delete query: ${error.message}`, "error");
        }
      });
      actions.appendChild(loadButton);
      actions.appendChild(deleteButton);
      item.appendChild(actions);
      if (query.storage_path) {
        const location = document.createElement("p");
        location.className = "text-muted";
        location.textContent = `Stored at ${query.storage_path}`;
        item.appendChild(location);
      }
      dom.savedQueriesList.appendChild(item);
    });
};

const fetchSavedQueriesFromServer = async (projectId) => {
  if (!projectId) {
    state.savedQueries = [];
    renderSavedQueries();
    setSaveQueryStatus("", "info");
    return;
  }
  try {
    const data = await safeFetchJson(buildApiUrl(`/projects/${encodeURIComponent(projectId)}/queries`));
    state.savedQueries = Array.isArray(data.queries) ? data.queries.slice() : [];
    renderSavedQueries();
    setSaveQueryStatus(
      state.savedQueries.length
        ? `Loaded ${state.savedQueries.length} saved quer${state.savedQueries.length === 1 ? "y" : "ies"}.`
        : "No saved queries yet.",
      "info",
    );
  } catch (error) {
    console.error("Failed to load saved queries from server", error);
    state.savedQueries = [];
    renderSavedQueries();
    setSaveQueryStatus(`Failed to load saved queries: ${error.message}`, "error");
  }
};

const saveQueryToServer = async (projectId, payload) => {
  const response = await fetch(buildApiUrl(`/projects/${encodeURIComponent(projectId)}/queries`), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const detail = await readErrorResponse(response);
    throw new Error(detail);
  }
  const data = await response.json();
  return data?.query;
};

const deleteQueryFromServer = async (projectId, queryId) => {
  const response = await fetch(
    buildApiUrl(`/projects/${encodeURIComponent(projectId)}/queries/${encodeURIComponent(queryId)}`),
    {
      method: "DELETE",
    },
  );
  if (!response.ok) {
    const detail = await readErrorResponse(response);
    throw new Error(detail);
  }
};

const handleSaveQuery = async () => {
  if (!state.projectId) {
    setSaveQueryStatus("Select a project before saving a query.", "error");
    return;
  }
  const name = dom.saveQueryName?.value.trim() || "";
  const description = dom.saveQueryDescription?.value.trim() || "";
  if (!name) {
    setSaveQueryStatus("Enter a name for this query.", "error");
    return;
  }
  collectFiltersFromUi();
  const filters = {
    date_from: state.filters.date_from,
    date_to: state.filters.date_to,
  };
  ALL_FACETS.forEach((facet) => {
    const values = state.filters[facet];
    if (Array.isArray(values) && values.length > 0) {
      filters[facet] = values.slice();
    }
  });

  const existing = state.savedQueries.find(
    (query) => query.project_id === state.projectId && query.name.toLowerCase() === name.toLowerCase(),
  );

  setSaveQueryStatus("Saving query…", "info");
  try {
    const saved = await saveQueryToServer(state.projectId, {
      id: existing?.id,
      name,
      description,
      filters,
    });
    if (dom.saveQueryName) {
      dom.saveQueryName.value = "";
    }
    if (dom.saveQueryDescription) {
      dom.saveQueryDescription.value = "";
    }
    if (saved) {
      const others = state.savedQueries.filter((item) => item.id !== saved.id);
      others.push(saved);
      others.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
      state.savedQueries = others;
      renderSavedQueries();
      const storageLabel = saved.storage_path ? ` (${saved.storage_path})` : "";
      setSaveQueryStatus(`Query saved to project 70QRY${storageLabel}.`, "success");
    } else {
      await fetchSavedQueriesFromServer(state.projectId);
    }
  } catch (error) {
    console.error("Failed to save query", error);
    setSaveQueryStatus(`Failed to save query: ${error.message}`, "error");
  }
};

const applySavedQuery = async (savedQuery) => {
  try {
    setStatus(`Loading saved query "${savedQuery.name}"…`, "busy");
    if (savedQuery.project_id && savedQuery.project_id !== state.projectId) {
      await selectProject(savedQuery.project_id, { autoLoad: false });
    }
    resetFilters();
    const savedFilters = savedQuery.filters || {};
    if (dom.dateFrom && savedFilters.date_from) {
      dom.dateFrom.value = savedFilters.date_from;
    }
    if (dom.dateTo && savedFilters.date_to) {
      dom.dateTo.value = savedFilters.date_to;
    }
    ALL_FACETS.forEach((facet) => {
      const container = dom.facetLists.get(facet);
      if (!container) {
        return;
      }
      const values = savedFilters[facet];
      if (!Array.isArray(values)) {
        return;
      }
      values.forEach((value) => {
        const checkbox = container.querySelector(`input[type="checkbox"][value="${cssEscape(String(value))}"]`);
        if (checkbox) {
          checkbox.checked = true;
        }
      });
    });
    collectFiltersFromUi();
    renderActiveFilters();
    state.page = 1;
    await loadResults();
    setActiveTab("tab-results", { force: true });
    setStatus(`Loaded saved query "${savedQuery.name}".`, "idle");
  } catch (error) {
    console.error(error);
    setStatus(`Failed to apply saved query: ${error.message}`, "error");
  }
};
const renderDetailGrid = (record) => {
  dom.previewDetails.innerHTML = "";
  const details = [
    ["Capture", formatDateTime(record.capture_timestamp)],
    ["File", record.file_name || deriveDisplayName(record)],
    [
      "ISO",
      record.iso != null && Number.isFinite(Number(record.iso))
        ? integerFormat.format(Number(record.iso))
        : null,
    ],
    ["Aperture", record.aperture != null ? record.aperture : null],
    [
      "Focal Length",
      record.focal_length != null && Number.isFinite(Number(record.focal_length))
        ? `${Number(record.focal_length)} mm`
        : null,
    ],
    [
      "EV",
      record.light_value != null && Number.isFinite(Number(record.light_value))
        ? evFormat.format(Number(record.light_value))
        : null,
    ],
    [
      "Camera",
      record.camera_model ||
        record.metadata?.exif?.Model ||
        record.metadata?.exif_meta?.Model ||
        null,
    ],
    [
      "Lens",
      record.lens || record.metadata?.exif?.Lens || record.metadata?.exif_meta?.Lens || null,
    ],
    ["Serial", record.metadata?.exif?.SerialNumber || null],
    [
      "Temperature",
      Number.isFinite(Number(record.temperature_c))
        ? `${floatFormat.format(Number(record.temperature_c))} °C`
        : null,
    ],
    [
      "Humidity",
      Number.isFinite(Number(record.humidity_percent))
        ? `${floatFormat.format(Number(record.humidity_percent))} %`
        : null,
    ],
    ["Weather", formatWeatherCode(record.weather_code)],
  ];
  const quantized = record.analysis?.quantized_avg || record.analysis?.quantizedAvg;
  if (quantized && typeof quantized === "object") {
    const parts = [];
    const q6 = quantized["6bit"] ?? quantized.sixBit ?? quantized["6"];
    const q4 = quantized["4bit"] ?? quantized.fourBit ?? quantized["4"];
    const q3 = quantized["3bit"] ?? quantized.threeBit ?? quantized["3"];
    if (q6 !== undefined && q6 !== null && q6 !== "") {
      parts.push(`6b: ${q6}`);
    }
    if (q4 !== undefined && q4 !== null && q4 !== "") {
      parts.push(`4b: ${q4}`);
    }
    if (q3 !== undefined && q3 !== null && q3 !== "") {
      parts.push(`3b: ${q3}`);
    }
    if (parts.length > 0) {
      details.push(["Quantized Avg", parts.join(" / ")]);
    }
  }
  const entries = details.filter(([, value]) => value !== null && value !== "");
  if (entries.length === 0) {
    const item = document.createElement("div");
    item.className = "detail-item";
    const labelNode = document.createElement("span");
    labelNode.className = "label";
    labelNode.textContent = "Details";
    const valueNode = document.createElement("span");
    valueNode.className = "value";
    valueNode.textContent = "No metadata available.";
    item.appendChild(labelNode);
    item.appendChild(valueNode);
    dom.previewDetails.appendChild(item);
    return;
  }
  entries.forEach(([label, value]) => {
    const item = document.createElement("div");
    item.className = "detail-item";
    const labelNode = document.createElement("span");
    labelNode.className = "label";
    labelNode.textContent = label;
    const valueNode = document.createElement("span");
    valueNode.className = "value";
    valueNode.textContent = value ?? "—";
    item.appendChild(labelNode);
    item.appendChild(valueNode);
    dom.previewDetails.appendChild(item);
  });
};

const resetCanvas = (canvas, messageNode, message) => {
  if (!canvas) {
    return;
  }
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.restore();
  }
  if (messageNode) {
    messageNode.textContent = message || "";
  }
};

const normaliseRgbChannels = (channels) => {
  if (!channels) {
    return {};
  }
  if (Array.isArray(channels)) {
    if (channels.length === 3 && channels.every((entry) => Array.isArray(entry))) {
      return { red: channels[0], green: channels[1], blue: channels[2] };
    }
    return { red: channels, green: [], blue: [] };
  }
  if (typeof channels === "object") {
    if (Array.isArray(channels.channels)) {
      return normaliseRgbChannels(channels.channels);
    }
    if (typeof channels.channels === "object") {
      return normaliseRgbChannels(channels.channels);
    }
    const red =
      channels.red ??
      channels.Red ??
      channels.r ??
      channels.R ??
      channels[0] ??
      channels["0"];
    const green =
      channels.green ??
      channels.Green ??
      channels.g ??
      channels.G ??
      channels[1] ??
      channels["1"];
    const blue =
      channels.blue ??
      channels.Blue ??
      channels.b ??
      channels.B ??
      channels[2] ??
      channels["2"];
    const result = {};
    if (Array.isArray(red)) {
      result.red = red;
    }
    if (Array.isArray(green)) {
      result.green = green;
    }
    if (Array.isArray(blue)) {
      result.blue = blue;
    }
    return result;
  }
  return {};
};

const renderLineHistogram = (canvas, messageNode, channels) => {
  if (!canvas) {
    return;
  }
  const cssWidth = canvas.clientWidth || canvas.width || 320;
  const cssHeight = canvas.clientHeight || canvas.height || 140;
  const ctx = prepareCanvas(canvas, cssWidth, cssHeight);
  if (!ctx) {
    return;
  }
  ctx.clearRect(0, 0, cssWidth, cssHeight);
  const normalised = normaliseRgbChannels(channels);
  const colors = {
    red: "rgba(244, 63, 94, 0.65)",
    green: "rgba(34, 197, 94, 0.5)",
    blue: "rgba(59, 130, 246, 0.5)",
  };
  let max = 0;
  Object.values(normalised).forEach((values) => {
    if (!Array.isArray(values)) {
      return;
    }
    values.forEach((value) => {
      const num = Number(value);
      if (Number.isFinite(num) && num > max) {
        max = num;
      }
    });
  });
  if (max === 0) {
    if (messageNode) {
      messageNode.textContent = "No RGB histogram data.";
    }
    return;
  }
  // draw background bars for a Lightroom-style occupancy visualization
  ctx.fillStyle = "rgba(15, 23, 42, 0.08)";
  ctx.fillRect(0, 0, cssWidth, cssHeight);
  Object.entries(normalised).forEach(([channel, values]) => {
    if (!Array.isArray(values) || values.length === 0) {
      return;
    }
    const fill = colors[channel] || "rgba(30, 41, 59, 0.4)";
    ctx.beginPath();
    ctx.fillStyle = fill;
    ctx.globalCompositeOperation = "screen";
    const barWidth = cssWidth / values.length;
    values.forEach((value, index) => {
      const x = index * barWidth;
      const y = cssHeight - (Number(value) / max) * cssHeight;
      ctx.fillRect(x, y, Math.max(1, barWidth), cssHeight - y);
    });
  });
  ctx.globalCompositeOperation = "source-over";
  Object.entries(normalised).forEach(([channel, values]) => {
    if (!Array.isArray(values) || values.length === 0) {
      return;
    }
    ctx.beginPath();
    ctx.strokeStyle = channel === "red" ? "#ef4444" : channel === "green" ? "#22c55e" : "#3b82f6";
    ctx.lineWidth = 1.2;
    const denominator = values.length > 1 ? values.length - 1 : 1;
    values.forEach((value, index) => {
      const x = (index / denominator) * cssWidth;
      const y = cssHeight - (Number(value) / max) * cssHeight;
      if (index === 0) {
        ctx.moveTo(x, y);
      } else {
        ctx.lineTo(x, y);
      }
    });
    ctx.stroke();
  });
  if (messageNode) {
    messageNode.textContent = "";
  }
};

const renderBarHistogram = (canvas, messageNode, values, color) => {
  if (!canvas) {
    return;
  }
  const cssWidth = canvas.clientWidth || canvas.width || 320;
  const cssHeight = canvas.clientHeight || canvas.height || 140;
  const ctx = prepareCanvas(canvas, cssWidth, cssHeight);
  if (!ctx) {
    return;
  }
  ctx.clearRect(0, 0, cssWidth, cssHeight);
  if (!Array.isArray(values) || values.length === 0) {
    if (messageNode) {
      messageNode.textContent = "No histogram data.";
    }
    return;
  }
  let max = 0;
  values.forEach((value) => {
    const num = Number(value);
    if (Number.isFinite(num) && num > max) {
      max = num;
    }
  });
  if (max === 0) {
    if (messageNode) {
      messageNode.textContent = "Histogram empty.";
    }
    return;
  }
  const barWidth = cssWidth / values.length;
  ctx.fillStyle = color || "#2563eb";
  values.forEach((value, index) => {
    const num = Number(value);
    const scaled = Number.isFinite(num) ? num : 0;
    const barHeight = (scaled / max) * (cssHeight - 2);
    ctx.fillRect(index * barWidth, cssHeight - barHeight, Math.max(1, barWidth - 1), barHeight);
  });
  if (messageNode) {
    messageNode.textContent = "";
  }
};

const renderHistograms = (record) => {
  const analysis = record.analysis || {};
  const histogram = analysis.histogram || analysis;
  if (!histogram || typeof histogram !== "object") {
    resetCanvas(dom.histogramRgb, dom.histogramRgbStatus, "No histogram data available.");
    resetCanvas(dom.histogramGray, dom.histogramGrayStatus, "");
    resetCanvas(dom.histogramBinned, dom.histogramBinnedStatus, "");
    return;
  }
  renderLineHistogram(dom.histogramRgb, dom.histogramRgbStatus, histogram.rgb ?? histogram);
  renderBarHistogram(dom.histogramGray, dom.histogramGrayStatus, histogram.grayscale || [], "#4c1d95");
  renderBarHistogram(
    dom.histogramBinned,
    dom.histogramBinnedStatus,
    histogram.grayscale_binned || histogram.grayscaleBinned || [],
    "#0d9488",
  );
};

const applyLoupeTransform = () => {
  if (!dom.loupeImage) {
    return;
  }
  dom.loupeImage.style.transform = `translate(${loupeState.translateX}px, ${loupeState.translateY}px) scale(${loupeState.scale})`;
};

const resetLoupe = () => {
  loupeState.scale = loupeState.minScale;
  loupeState.translateX = 0;
  loupeState.translateY = 0;
  loupeState.pointerId = null;
  loupeState.isPanning = false;
  if (dom.loupeStage) {
    dom.loupeStage.classList.remove("is-dragging");
  }
  applyLoupeTransform();
};

const closeLoupeOverlay = () => {
  if (!loupeState.active) {
    return;
  }
  loupeState.active = false;
  loupeState.minScale = 1;
  loupeState.maxScale = 4;
  resetLoupe();
  if (dom.loupeOverlay) {
    dom.loupeOverlay.hidden = true;
    dom.loupeOverlay.setAttribute("aria-hidden", "true");
  }
  if (dom.previewLoupe) {
    try {
      dom.previewLoupe.focus({ preventScroll: true });
    } catch (_err) {
      dom.previewLoupe.focus();
    }
  }
  if (dom.loupeImage) {
    dom.loupeImage.src = "";
  }
};

const handleLoupeWheel = (event) => {
  if (!loupeState.active) {
    return;
  }
  if (!dom.loupeImage) {
    return;
  }
  event.preventDefault();
  const delta = event.deltaY < 0 ? 0.15 : -0.15;
  const nextScale = clamp(loupeState.scale + delta, loupeState.minScale, loupeState.maxScale);
  if (nextScale === loupeState.scale) {
    return;
  }
  const rect = dom.loupeImage.getBoundingClientRect();
  const offsetX = event.clientX - rect.left;
  const offsetY = event.clientY - rect.top;
  const ratio = nextScale / loupeState.scale;
  loupeState.translateX = offsetX - ratio * (offsetX - loupeState.translateX);
  loupeState.translateY = offsetY - ratio * (offsetY - loupeState.translateY);
  loupeState.scale = nextScale;
  applyLoupeTransform();
};

const beginLoupePan = (event) => {
  if (!loupeState.active || !dom.loupeStage) {
    return;
  }
  event.preventDefault();
  loupeState.pointerId = event.pointerId;
  loupeState.isPanning = true;
  loupeState.pointerOriginX = event.clientX;
  loupeState.pointerOriginY = event.clientY;
  loupeState.originTranslateX = loupeState.translateX;
  loupeState.originTranslateY = loupeState.translateY;
  dom.loupeStage.classList.add("is-dragging");
  if (dom.loupeStage.setPointerCapture) {
    dom.loupeStage.setPointerCapture(event.pointerId);
  }
};

const updateLoupePan = (event) => {
  if (!loupeState.active || !loupeState.isPanning || event.pointerId !== loupeState.pointerId) {
    return;
  }
  event.preventDefault();
  loupeState.translateX = loupeState.originTranslateX + (event.clientX - loupeState.pointerOriginX);
  loupeState.translateY = loupeState.originTranslateY + (event.clientY - loupeState.pointerOriginY);
  applyLoupeTransform();
};

const endLoupePan = (event) => {
  if (!loupeState.isPanning || event.pointerId !== loupeState.pointerId) {
    return;
  }
  event.preventDefault();
  loupeState.isPanning = false;
  loupeState.pointerId = null;
  if (dom.loupeStage) {
    dom.loupeStage.classList.remove("is-dragging");
    if (dom.loupeStage.releasePointerCapture) {
      dom.loupeStage.releasePointerCapture(event.pointerId);
    }
  }
};

const calibrateLoupeBounds = (preserveTransform = false) => {
  if (!dom.loupeImage || !dom.loupeStage) {
    return;
  }
  const stageRect = dom.loupeStage.getBoundingClientRect();
  if (!stageRect.width || !stageRect.height) {
    return;
  }
  const previousScale = loupeState.scale;
  const previousMin = loupeState.minScale;
  const naturalWidth = dom.loupeImage.naturalWidth || stageRect.width;
  const naturalHeight = dom.loupeImage.naturalHeight || stageRect.height;
  const fitScale = Math.min(stageRect.width / naturalWidth, stageRect.height / naturalHeight, 1);
  loupeState.minScale = fitScale > 0 && Number.isFinite(fitScale) ? fitScale : 1;
  loupeState.maxScale = Math.max(4, loupeState.minScale * 6);
  const relative = preserveTransform && previousMin > 0 ? previousScale / previousMin : 1;
  loupeState.scale = clamp(loupeState.minScale * relative, loupeState.minScale, loupeState.maxScale);
  if (preserveTransform && relative !== 1) {
    const scaleRatio = loupeState.scale / (previousScale || loupeState.scale);
    loupeState.translateX *= scaleRatio;
    loupeState.translateY *= scaleRatio;
  } else {
    loupeState.translateX = 0;
    loupeState.translateY = 0;
  }
  applyLoupeTransform();
};

const openLoupe = () => {
  if (!dom.previewLoupe) {
    return;
  }
  const url = dom.previewLoupe.dataset.fullUrl;
  if (!url || !dom.loupeOverlay || !dom.loupeImage) {
    return;
  }
  loupeState.active = true;
  loupeState.minScale = 1;
  loupeState.maxScale = 4;
  dom.loupeOverlay.hidden = false;
  dom.loupeOverlay.setAttribute("aria-hidden", "false");
  if (typeof dom.loupeOverlay.focus === "function") {
    dom.loupeOverlay.focus();
  }
  // Reset immediately so prior transforms do not flash.
  resetLoupe();
  dom.loupeImage.alt = dom.previewImage?.alt || "Zoomed image";
  dom.loupeImage.src = url;
  if (dom.loupeImage.complete) {
    calibrateLoupeBounds(false);
  }
};

const openPreview = (index) => {
  const record = state.results[index];
  if (!record) {
    return;
  }
  closeLoupeOverlay();
  state.previewIndex = index;
  state.previewRecord = record;
  dom.previewModal.classList.add("active");
  dom.previewModal.setAttribute("aria-hidden", "false");
  const displayName = deriveDisplayName(record, index);
  const previewUrl = buildPreviewUrl(record, PREVIEW_CONFIG.defaultSize);
  const previewCandidates = buildPreviewCandidates(record);
  const primaryPreview = previewCandidates[0]?.url || previewUrl;
  dom.previewImage.removeAttribute("srcset");
  dom.previewImage.alt = displayName || "Image preview";
  if (primaryPreview) {
    dom.previewImage.src = primaryPreview;
    if (previewCandidates.length > 0) {
      const primaryIndex = previewCandidates.findIndex((item) => item.url === primaryPreview);
      const srcSet = buildPreviewSrcsetFromCandidates(previewCandidates);
      if (srcSet) {
        dom.previewImage.srcset = srcSet;
      }
      attachPreviewFallback(dom.previewImage, previewCandidates, primaryIndex >= 0 ? primaryIndex : 0);
    }
  } else {
    dom.previewImage.src = "";
  }
  if (dom.previewPrev) {
    dom.previewPrev.disabled = index <= 0;
  }
  if (dom.previewNext) {
    dom.previewNext.disabled = index >= state.results.length - 1;
  }
  if (dom.previewLoupe) {
    const largestCandidate = previewCandidates
      .filter((entry) => Number.isFinite(entry.width))
      .sort((a, b) => (a.width ?? 0) - (b.width ?? 0))
      .pop();
    const fullCandidateUrl = largestCandidate?.url || "";
    const hasLarger = largestCandidate && (largestCandidate.width ?? 0) >= 1920;
    if (fullCandidateUrl && hasLarger) {
      dom.previewLoupe.dataset.fullUrl = fullCandidateUrl;
      dom.previewLoupe.hidden = false;
      dom.previewLoupe.disabled = false;
    } else {
      dom.previewLoupe.dataset.fullUrl = "";
      dom.previewLoupe.hidden = true;
      dom.previewLoupe.disabled = true;
    }
  }
  renderDetailGrid(record);
  renderHistograms(record);
};

const closePreview = () => {
  closeLoupeOverlay();
  state.previewIndex = -1;
  state.previewRecord = null;
  dom.previewModal.classList.remove("active");
  dom.previewModal.setAttribute("aria-hidden", "true");
};

const navigatePreview = (direction) => {
  if (!Array.isArray(state.results) || state.results.length === 0) {
    return;
  }
  const nextIndex = state.previewIndex + direction;
  if (nextIndex < 0 || nextIndex >= state.results.length) {
    return;
  }
  openPreview(nextIndex);
};

const loadProjects = async () => {
  setStatus("Loading projects…", "busy");
  try {
    const data = await safeFetchJson(buildApiUrl("/projects"));
    state.projects = Array.isArray(data.projects) ? data.projects : [];
    state.projectMap = new Map(state.projects.map((project) => [project.project_id, project]));
    populateProjectSelect();
    if (state.projects.length === 0) {
      setStatus("No projects available.", "idle");
      dom.contextStatus.textContent = "No projects were returned by the API.";
    } else {
      setStatus("Projects loaded. Select one to begin.", "idle");
      dom.contextStatus.textContent = "Choose a project to load facets and run queries.";
      const hasExistingSelection =
        typeof state.projectId === "string" && state.projectMap.has(state.projectId);
      if (hasExistingSelection) {
        if (dom.projectSelect && dom.projectSelect.value !== state.projectId) {
          dom.projectSelect.value = state.projectId;
        }
        state.projectSummary = state.projectMap.get(state.projectId) || null;
        applyProjectSummary(state.projectSummary);
      } else {
        const firstProject = state.projects[0];
        if (firstProject) {
          await selectProject(firstProject.project_id, { autoLoad: true });
        }
      }
    }
  } catch (error) {
    console.error(error);
    setStatus(`Failed to load projects: ${error.message}`, "error");
    dom.contextStatus.textContent = "Unable to reach the API. Retry or check the service logs.";
  }
};

const setActiveTab = (targetId, options = {}) => {
  if (!targetId || !dom.tabPanels.has(targetId)) {
    return;
  }
  const { userInitiated = false, force = false } = options;
  if (!force && state.pinnedTab && state.pinnedTab !== targetId && !userInitiated) {
    return;
  }
  dom.tabButtons.forEach((button) => {
    const isActive = button.dataset.target === targetId;
    button.classList.toggle("active", isActive);
  });
  dom.tabPanels.forEach((panel, id) => {
    panel.classList.toggle("active", id === targetId);
  });
  state.activeTab = targetId;
  if (userInitiated || force || !state.pinnedTab) {
    state.pinnedTab = targetId;
  }
  if (targetId === "tab-render") {
    ensureRenderTabReady();
  } else if (targetId === "tab-saved") {
    renderSavedQueries();
    setSaveQueryStatus("", "info");
  }
};

const handleTabClick = (event) => {
  const targetId = event.currentTarget.dataset.target;
  if (!targetId) {
    return;
  }
  setActiveTab(targetId, { userInitiated: true });
};

const registerEventListeners = () => {
  if (dom.projectSelect) {
    dom.projectSelect.addEventListener("change", () => {
      const projectId = dom.projectSelect.value;
      void selectProject(projectId, { autoLoad: true });
    });
  }
  const handleFilterInput = () => {
    collectFiltersFromUi();
    renderActiveFilters();
    state.page = 1;
    scheduleAutoRun();
    scheduleRenderStatsUpdate();
  };
  if (dom.dateFrom) {
    dom.dateFrom.addEventListener("change", handleFilterInput);
  }
  if (dom.dateTo) {
    dom.dateTo.addEventListener("change", handleFilterInput);
  }
  dom.facetLists.forEach((container) => {
    if (!container) {
      return;
    }
    container.addEventListener("change", handleFilterInput);
  });
  if (dom.queryForm) {
    dom.queryForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      cancelAutoRun();
      state.page = 1;
      setActiveTab("tab-results");
      await loadResults();
    });
  } else if (dom.runButton) {
    dom.runButton.addEventListener("click", async () => {
      state.page = 1;
      setActiveTab("tab-results");
      await loadResults();
    });
  }
  if (dom.resetButton) {
    dom.resetButton.addEventListener("click", () => {
      resetFilters();
      if (state.projectSummary) {
        applyProjectSummary(state.projectSummary);
      }
      collectFiltersFromUi();
      renderActiveFilters();
      state.page = 1;
      scheduleAutoRun();
      scheduleRenderStatsUpdate();
    });
  }
  if (dom.nukeButton) {
    dom.nukeButton.addEventListener("click", () => {
      try {
        window.localStorage.clear();
      } catch (_err) {
        // ignored
      }
      const now = Date.now().toString();
      const url = new URL(window.location.href);
      url.searchParams.set("_nuke", now);
      window.location.href = url.toString();
    });
  }
  if (dom.renderOutputMode) {
    dom.renderOutputMode.addEventListener("change", () => {
      updateRenderButtonLabel();
    });
  }
  if (dom.renderOverlayToggle) {
    dom.renderOverlayToggle.addEventListener("change", () => {
      syncOverlayControls();
    });
  }
  if (dom.renderOverlayTransparent) {
    dom.renderOverlayTransparent.addEventListener("change", () => {
      syncOverlayControls();
    });
  }
  if (dom.renderVideoButton) {
    dom.renderVideoButton.addEventListener("click", () => {
      void renderVideo();
    });
  }
  if (dom.renderFpsInput) {
    dom.renderFpsInput.addEventListener("change", () => {
      const value = Number(dom.renderFpsInput.value);
      if (!Number.isFinite(value) || value <= 0) {
        dom.renderFpsInput.value = "12";
        return;
      }
      const clamped = Math.min(120, Math.max(1, Math.round(value)));
      dom.renderFpsInput.value = String(clamped);
    });
  }
  if (dom.renderSizeGroup) {
    dom.renderSizeGroup.addEventListener("change", (event) => {
      const target = event.target;
      if (!(target instanceof HTMLInputElement) || target.name !== "render-size") {
        return;
      }
      setSelectedRenderSize(target.value);
      highlightSelectedRenderSize();
      if (dom.renderVideoButton) {
        const detail = state.renderStats.sizes.find((item) => item.size === target.value);
        const hasFramesForSize = detail ? detail.frames > 0 : state.renderStats.total > 0;
        dom.renderVideoButton.disabled = !state.projectId || !hasFramesForSize;
      }
      scheduleRenderStatsUpdate();
    });
  }
  if (dom.saveQueryButton) {
    dom.saveQueryButton.addEventListener("click", () => {
      void handleSaveQuery();
    });
  }
  dom.prevPage.addEventListener("click", () => paginate(-1));
  dom.nextPage.addEventListener("click", () => paginate(1));
  if (dom.firstPage) {
    dom.firstPage.addEventListener("click", () => {
      void navigateToPage(1);
    });
  }
  if (dom.lastPage) {
    dom.lastPage.addEventListener("click", () => {
      const totalPages = getTotalPages();
      if (totalPages !== null) {
        void navigateToPage(totalPages);
      }
    });
  }
  if (dom.pageJumpGo) {
    dom.pageJumpGo.addEventListener("click", () => {
      if (!dom.pageJumpInput) {
        return;
      }
      const target = Number(dom.pageJumpInput.value);
      if (Number.isFinite(target)) {
        void navigateToPage(target);
      }
    });
  }
  if (dom.pageJumpInput) {
    dom.pageJumpInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        const target = Number(dom.pageJumpInput.value);
        if (Number.isFinite(target)) {
          event.preventDefault();
          void navigateToPage(target);
        }
      }
    });
  }
  dom.downloadCsv.addEventListener("click", () => downloadExport("csv"));
  dom.downloadExcel.addEventListener("click", () => downloadExport("excel"));
  if (dom.lightTimelineButton) {
    dom.lightTimelineButton.addEventListener("click", openTimelineModal);
  }
  if (dom.timelineClose) {
    dom.timelineClose.addEventListener("click", closeTimelineModal);
  }
  if (dom.timelineModal) {
    dom.timelineModal.addEventListener("click", (event) => {
      if (event.target === dom.timelineModal) {
        closeTimelineModal();
      }
    });
  }
  dom.tabButtons.forEach((button) => button.addEventListener("click", handleTabClick));
  dom.activeFilters.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof HTMLElement)) {
      return;
    }
    if (target.tagName === "BUTTON") {
      const chip = target.closest(".filter-chip");
      if (!chip) {
        return;
      }
      const key = chip.dataset.filterKey;
      const value = chip.dataset.filterValue;
      removeFilter(key, value);
    }
  });
  dom.resultsGrid.addEventListener("click", (event) => {
    const card = event.target instanceof HTMLElement ? event.target.closest(".result-card") : null;
    if (!card) {
      return;
    }
    const index = Number(card.dataset.index);
    if (!Number.isFinite(index)) {
      return;
    }
    openPreview(index);
  });
  dom.previewClose.addEventListener("click", closePreview);
  dom.previewModal.addEventListener("click", (event) => {
    if (event.target === dom.previewModal) {
      closePreview();
    }
  });
  if (dom.previewPrev) {
    dom.previewPrev.addEventListener("click", () => navigatePreview(-1));
  }
  if (dom.previewNext) {
    dom.previewNext.addEventListener("click", () => navigatePreview(1));
  }
  if (dom.previewLoupe) {
    dom.previewLoupe.addEventListener("click", openLoupe);
  }
  if (dom.loupeClose) {
    dom.loupeClose.addEventListener("click", closeLoupeOverlay);
  }
  if (dom.loupeOverlay) {
    dom.loupeOverlay.addEventListener("click", (event) => {
      if (event.target === dom.loupeOverlay) {
        closeLoupeOverlay();
      }
    });
    dom.loupeOverlay.addEventListener(
      "wheel",
      (event) => {
        if (!loupeState.active) {
          return;
        }
        handleLoupeWheel(event);
      },
      { passive: false },
    );
  }
  if (dom.loupeStage) {
    dom.loupeStage.addEventListener("pointerdown", (event) => {
      if (!loupeState.active) {
        return;
      }
      beginLoupePan(event);
    });
  }
  if (dom.loupeImage) {
    dom.loupeImage.addEventListener("load", () => {
      if (loupeState.active) {
        calibrateLoupeBounds(false);
      }
    });
  }
  window.addEventListener("resize", () => {
    if (loupeState.active) {
      calibrateLoupeBounds(true);
    }
  });
  window.addEventListener("pointermove", (event) => {
    if (!loupeState.active) {
      return;
    }
    updateLoupePan(event);
  });
  window.addEventListener("pointerup", (event) => {
    if (!loupeState.active) {
      return;
    }
    endLoupePan(event);
  });
  window.addEventListener("pointercancel", (event) => {
    if (!loupeState.active) {
      return;
    }
    endLoupePan(event);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (loupeState.active) {
        closeLoupeOverlay();
        event.preventDefault();
        return;
      }
      closePreview();
      closeTimelineModal();
      return;
    }
    if (dom.previewModal.classList.contains("active") && !loupeState.active) {
      if (event.key === "ArrowLeft") {
        navigatePreview(-1);
      } else if (event.key === "ArrowRight") {
        navigatePreview(1);
      }
    }
  });
};

const init = async () => {
  populateRenderSizeOptions();
  updateRenderButtonLabel();
  syncOverlayControls();
  initializeEncoderLite();
  state.savedQueries = [];
  renderSavedQueries();
  setSaveQueryStatus("Select a project to load saved queries.", "info");
  clearRenderStats("Select a project to view render stats.");
  registerEventListeners();
  resetFilters();
  await loadProjects();
};

init().catch((error) => {
  console.error("Failed to bootstrap UI", error);
  setStatus(`Initialisation failed: ${error.message}`, "error");
});
