const DEFAULT_POLL_INTERVAL = 600;
const TERMINAL_STATES = new Set(['done', 'cancelled', 'error']);

export async function runExportJob(options = {}) {
  const {
    type,
    payload = {},
    onQueued,
    onStatus,
    onTerminal,
    shouldCancel,
    pollInterval = DEFAULT_POLL_INTERVAL,
    signal,
  } = options;

  ensureType(type);

  const requestBody = createRequestBody(type, payload);
  const { jobId, data } = await startJob({ body: requestBody, signal });

  if (onQueued) {
    onQueued(jobId, data);
  }

  let cancelSent = false;
  const pollMs = normalizePollInterval(pollInterval);

  while (true) {
    if (signal?.aborted) {
      throw new DOMException('Export aborted', 'AbortError');
    }

    if (!cancelSent && shouldCancel?.(jobId)) {
      cancelSent = true;
      await cancelJob(jobId);
    }

    const status = await fetchStatus(jobId, signal);
    if (onStatus) {
      onStatus(status);
    }

    if (TERMINAL_STATES.has(status.state)) {
      if (onTerminal) {
        onTerminal(status);
      }
      return status;
    }

    if (pollMs > 0) {
      await delay(pollMs);
    }
  }
}

async function startJob({ body, signal }) {
  try {
    const response = await fetch('/api/start-export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
      signal,
    });

    if (!response.ok) {
      const err = new Error(`start-export failed (${response.status})`);
      err.response = response;
      err.stage = 'start';
      throw err;
    }

    const data = await response.json();
    const jobId = data.jobId || data.id;

    if (!jobId) {
      const err = new Error('start-export response missing jobId');
      err.stage = 'start';
      throw err;
    }

    return { jobId, data };
  } catch (err) {
    if (err.name === 'AbortError') {
      throw err;
    }
    if (!err.stage) {
      err.stage = 'start';
    }
    throw err;
  }
}

async function fetchStatus(jobId, signal) {
  try {
    const response = await fetch(`/api/job-status?id=${encodeURIComponent(jobId)}`, {
      cache: 'no-store',
      signal,
    });

    if (!response.ok) {
      const err = new Error(`job-status failed (${response.status})`);
      err.response = response;
      err.stage = 'status';
      err.jobId = jobId;
      throw err;
    }

    return response.json();
  } catch (err) {
    if (err.name === 'AbortError') {
      throw err;
    }
    if (!err.stage) {
      err.stage = 'status';
      err.jobId = jobId;
    }
    throw err;
  }
}

async function cancelJob(jobId) {
  try {
    await fetch(`/api/cancel-job?id=${encodeURIComponent(jobId)}`, {
      method: 'POST',
    });
  } catch {}
}

function ensureType(type) {
  if (!type) {
    throw new Error('runExportJob requires a type');
  }
}

function createRequestBody(type, payload) {
  return JSON.stringify({ type, ...payload });
}

function normalizePollInterval(value) {
  const num = Number(value);
  if (!Number.isFinite(num) || num < 0) {
    return DEFAULT_POLL_INTERVAL;
  }
  return num;
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
