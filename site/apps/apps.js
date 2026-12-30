const rows = [...document.querySelectorAll('tbody tr')]
const buttons = [...document.querySelectorAll('[data-show]')]
const search = document.querySelector('#search')
let shown = ''

function update() {
  const words = search.value.toLowerCase().split(/\s+/).filter(Boolean)
  for (const row of rows) {
    const text = row.querySelector('th').textContent.toLowerCase()
    row.hidden = (shown && row.dataset.status !== shown) || !words.every((word) => text.includes(word))
  }
  document.querySelector('#nothing').hidden = rows.some((row) => !row.hidden)
}

for (const button of buttons) {
  button.addEventListener('click', () => {
    shown = button.dataset.show
    for (const other of buttons) other.setAttribute('aria-pressed', other === button)
    update()
  })
}
search.addEventListener('input', update)
document.querySelector('#tools').hidden = false
update()