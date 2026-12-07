const attendanceForm = document.getElementById('attendance-form');
const startButton = document.getElementById('attendance-start');
const stopButton = document.getElementById('attendance-stop');
const stopAtInput = document.getElementById('attendance-stop-at');
const modeInput = document.getElementById('attendance-mode');
const locationInput = document.getElementById('attendance-location');
const preview = document.getElementById('attendance-preview');
const report = document.getElementById('attendance-report');
const statusLine = document.getElementById('attendance-status');

let previewUrl;
let watching = false;
let stopping = false;
let actionPending = false;

async function post(url, body) {
  const response = await fetch(url, {method: 'POST', body});
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'تعذّر تنفيذ الطلب.');
  }
}

function clearPreview() {
  preview.hidden = true;
  preview.removeAttribute('src');
  if (previewUrl) {
    URL.revokeObjectURL(previewUrl);
    previewUrl = undefined;
  }
}

async function refresh() {
  try {
    const response = await fetch('/api/status', {cache: 'no-store'});
    if (!response.ok) throw new Error('تعذّر قراءة حالة الجلسة.');
    const state = await response.json();
    const running = state.status === 'running';
    startButton.disabled = running || actionPending;
    locationInput.disabled = running;
    modeInput.disabled = running;
    stopAtInput.disabled = running;
    stopButton.hidden = !running;
    stopButton.disabled = stopping;
    report.hidden = state.status !== 'completed';

    if (running) {
      watching = true;
      statusLine.textContent = stopping ? 'جاري حفظ السجل…' : 'جلسة الكاميرا جارية.';
      if (!stopping && state.stop_at) {
        statusLine.textContent += ' الإيقاف التلقائي اليوم الساعة ' + state.stop_at + ' بتوقيت السعودية.';
      }
      const frame = await fetch('/api/frame', {cache: 'no-store'});
      if (frame.status === 200) {
        const previousUrl = previewUrl;
        previewUrl = URL.createObjectURL(await frame.blob());
        preview.src = previewUrl;
        preview.hidden = false;
        if (previousUrl) URL.revokeObjectURL(previousUrl);
      }
    } else {
      if (state.status === 'completed' && watching) {
        window.location.reload();
        return;
      }
      watching = false;
      stopping = false;
      clearPreview();
      if (state.status === 'completed') statusLine.textContent = 'تم حفظ الجلسة في سجل الحضور.';
      if (state.status === 'error') statusLine.textContent = state.error;
    }
  } catch (error) {
    statusLine.textContent = error.message;
  }
  window.setTimeout(refresh, watching ? 220 : 1000);
}

attendanceForm.addEventListener('submit', async event => {
  event.preventDefault();
  actionPending = true;
  startButton.disabled = true;
  try {
    await post('/api/start', new URLSearchParams({
      location: locationInput.value.trim(), mode: modeInput.value, stop_at: stopAtInput.value
    }));
    watching = true;
    statusLine.textContent = 'جاري تشغيل الكاميرا…';
  } catch (error) {
    statusLine.textContent = error.message;
    startButton.disabled = false;
  } finally {
    actionPending = false;
  }
});

stopButton.addEventListener('click', async () => {
  stopping = true;
  stopButton.disabled = true;
  try {
    await post('/api/stop');
  } catch (error) {
    stopping = false;
    stopButton.disabled = false;
    statusLine.textContent = error.message;
  }
});

refresh();