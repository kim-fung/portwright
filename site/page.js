const modes = document.querySelector('#modes');
const buttons = modes.querySelectorAll('button');
modes.hidden = false;
for (const button of buttons) {
  button.addEventListener('click', () => {
    for (const other of buttons) {
      other.setAttribute('aria-pressed', String(other === button));
      document.getElementById(other.getAttribute('aria-controls')).hidden = other !== button;
    }
  });
}

const copy = document.querySelector('#copy');
if (navigator.clipboard?.writeText) {
  copy.hidden = false;
  copy.addEventListener('click', async () => {
    const hint = document.querySelector('.hint');
    try {
      await navigator.clipboard.writeText(document.querySelector('#commands').textContent);
      hint.textContent = 'Copied. Paste the commands into PowerShell.';
    } catch {
      hint.textContent = 'Clipboard unavailable. Select the commands and copy them manually.';
    }
  });
}
