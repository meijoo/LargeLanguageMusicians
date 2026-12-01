'use strict';
// Native controls keep all core report content readable without JavaScript.
const traceButtons = [...document.querySelectorAll('[data-trace]')];
const panels = [...document.querySelectorAll('.trace-panel')];
function showTrace(id) {
  panels.forEach(panel => { panel.hidden = panel.id !== id; });
  traceButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.trace === id)));
}
traceButtons.forEach(button => button.addEventListener('click', () => showTrace(button.dataset.trace)));
showTrace('ab31');

// Avoid overlapping playback while preserving the listener's chosen position.
document.querySelectorAll('audio').forEach(player => player.addEventListener('play', () => {
  document.querySelectorAll('audio').forEach(other => { if (other !== player) other.pause(); });
}));

fetch('data/results-summary.json').then(response => {
  if (!response.ok) throw new Error('Inventory could not be loaded.');
  return response.json();
}).then(data => {
  const select = document.querySelector('#run-filter');
  const body = document.querySelector('#run-table');
  const count = document.querySelector('#run-count');
  function render() {
    const rows = data.runs.filter(row => select.value === 'all' ||
      (select.value === 'other' ? !['complete', 'failed'].includes(row.status) : row.status === select.value));
    body.replaceChildren(...rows.map(row => {
      const tr = document.createElement('tr');
      [row.run, row.status, row.bars ?? 'not retained', row.model ?? 'not retained', row.failure_type ?? '—'].forEach((value, index) => {
        const cell = document.createElement(index === 0 ? 'th' : 'td');
        if (index === 0) cell.scope = 'row';
        cell.textContent = value;
        tr.append(cell);
      });
      return tr;
    }));
    count.textContent = `${rows.length} of ${data.runs.length} runs`;
  }
  select.addEventListener('change', render);
  render();
}).catch(() => {
  document.querySelector('#run-count').textContent = 'Download the JSON inventory below to inspect the runs.';
});
