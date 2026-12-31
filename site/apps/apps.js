const rows = [...document.querySelectorAll('tbody tr')]
const buttons = [...document.querySelectorAll('[data-show]')]
const search = document.querySelector('#search')
const group = document.querySelector('#group')
let shown = ''

function update() {
  const words = search.value.toLowerCase().split(/\s+/).filter(Boolean)
  for (const row of rows) {
    const text = row.querySelector('th').textContent.toLowerCase()
    row.hidden = (shown && row.dataset.status !== shown) || (group.value && row.dataset.group !== group.value) || !words.every((word) => text.includes(word))
  }
  const inGroup = rows.filter((row) => !group.value || row.dataset.group === group.value)
  for (const button of buttons) {
    const kind = button.dataset.show
    button.querySelector('span').textContent = inGroup.filter((row) => !kind || row.dataset.status === kind).length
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
group.addEventListener('change', update)
document.querySelector('#tools').hidden = false
update()