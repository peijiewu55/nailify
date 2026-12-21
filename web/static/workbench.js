window.addEventListener('pageshow', event => {
  if (event.persisted && document.querySelector('.account form')) location.reload();
});

for (const zone of document.querySelectorAll(".drop")) {
  const input = zone.querySelector("input"), caption = zone.querySelector("span");
  // The transparent native input covers the whole zone and handles clicks and drops.
  input.addEventListener("change", () => {
    caption.textContent = input.files[0]?.name || "或拖放一个文件到这里";
    zone.classList.remove("dragging");
  });
  input.addEventListener("dragenter", () => zone.classList.add("dragging"));
  for (const event of ["dragleave", "drop"]) {
    input.addEventListener(event, () => zone.classList.remove("dragging"));
  }
}

const panel = document.querySelector("#tasks");
async function refreshTasks() {
  try {
    const response = await fetch("/tasks", {cache:"no-store"});
    if (response.ok) {
      const html = await response.text();
      if (panel.dataset.last !== html) {
        panel.innerHTML = html;
        panel.dataset.last = html;
      }
    }
  } finally {
    setTimeout(refreshTasks, panel.querySelector('[data-active="1"]') ? 1200 : 5000);
  }
}
if (panel) refreshTasks();


const one = selector => document.querySelector(selector);
const all = selector => [...document.querySelectorAll(selector)];
for (const link of all('.links a')) {
  link.target = '_blank';
  link.rel = 'noopener';
}

const popover = document.createElement('div');
popover.className = 'tooltip';
popover.hidden = true;
document.body.append(popover);
for (const hint of all('.hint')) {
  function show() {
    popover.textContent = hint.dataset.help;
    popover.hidden = false;
    const rect = hint.getBoundingClientRect();
    popover.style.left = Math.max(8, Math.min(innerWidth - popover.offsetWidth - 8, rect.left - 60)) + 'px';
    popover.style.top = (rect.top > popover.offsetHeight + 12 ? rect.top - popover.offsetHeight - 8 : rect.bottom + 8) + 'px';
  }
  hint.onfocus = hint.onmouseenter = hint.onclick = show;
  hint.onblur = hint.onmouseleave = () => popover.hidden = true;
}
window.addEventListener('scroll', () => popover.hidden = true);
window.addEventListener('keydown', event => { if (event.key === 'Escape') popover.hidden = true; });

function replay(screen) {
  const image = screen.querySelector('.motion');
  image.src = image.src.split('?')[0] + '?start=' + Date.now();
}
all('[data-example]').forEach((tab,index) => {
  tab.onclick = () => {
    all('[data-example]').forEach(button => button.setAttribute('aria-pressed', button === tab));
    all('.example').forEach((screen,i) => {
      screen.hidden = i !== index;
      if (!screen.hidden) screen.querySelector('.motion').loading = 'eager';
    });
  };
});
all('.replay').forEach(btn => btn.onclick = () => replay(btn.closest('.example')));

if (one('.experiment')) {
  const [sources, targets] = JSON.parse(one('#materials').textContent);
  const fields = one('.experiment').elements;
  const preset = one('#preset');
  fields.solver.onchange = () => {
    const palette = fields.solver.value === 'palette';
    one('#palette-note').hidden = !palette;
    for (const key of ['motion_weight', 'sweeps', 'close_loop']) fields[key].disabled = palette;
  };
  fields.solver.onchange();
  function preview() {
    const source = fields.source.value, target = fields.target.value;
    if (!sources[source] || !targets[target]) return;
    const gif = targets[target], side = Number(fields.side.value);
    fields.frames.max = gif.frames;
    one('#source-image').src = sources[source].url;
    one('#target-image').src = gif.url;
    one('#crop-image').src = '/crop/' + source + '/' + target + '?native=' + Number(!side);
    const w = side || gif.width, h = side || gif.height;
    one('#size').textContent = w+' × '+h+'　·　'+(w*h).toLocaleString()+' 像素　·　'+fields.frames.value+' / '+gif.frames+' 帧';
  }
  function configure() {
    const side = preset.value;
    if (side !== 'custom' && targets[fields.target.value]) {
      fields.side.value = side;
      fields.frames.value = Math.min(targets[fields.target.value].frames, {'32':8,'64':16}[side] || Infinity);
    }
    preview();
  }
  fields.side.oninput = fields.frames.oninput = () => {preset.value='custom'; preview();};
  fields.source.onchange = preview;
  fields.target.onchange = preset.onchange = configure;
  configure();
  one('.experiment').onsubmit = event => {
    if (['render','evaluate'].includes(event.submitter?.value) && !fields.parent.value) {
      event.preventDefault();
      fields.parent.focus();
      alert('请先在复用已有排列中选择实验。');
    }
  };
}

if (one('#cards')) {
  const cards = all('#cards article'), filters = one('#filters').elements;
  const favorites = new Set(JSON.parse(localStorage.getItem('nailify-stars') || '[]'));
  const names = ['source','solver','animation','size','frames'];
  const id = new URLSearchParams(location.search).get('id');
  for (const key of names) {
    for (const value of new Set(cards.map(c => c.dataset[key]))) filters[key].add(new Option(value,value));
  }
  function filter() {
    const order = filters.sort.value;
    const sorted = cards.slice();
    if (order !== 'date') sorted.sort((a,b) => (order==='time'?1:-1)*(a.dataset[order]-b.dataset[order]));
    for (const card of sorted) {
      card.hidden = Boolean((id && card.dataset.id!==id) || (filters.stars.checked && !favorites.has(card.dataset.id)) ||
        names.some(k => filters[k].value && card.dataset[k] !== filters[k].value));
      if (card.hidden) {
        const box = card.querySelector('[name=id]');
        if (box) box.checked = false;
      }
      card.querySelector('.star').textContent = favorites.has(card.dataset.id) ? '★' : '☆';
      one('#cards').append(card);
    }
    one('#found').textContent = cards.filter(c=>!c.hidden).length+' 组实验';
  }
  cards.forEach(card => card.querySelector('.star').onclick = () => {
    const key = card.dataset.id;
    if (favorites.has(key)) favorites.delete(key); else favorites.add(key);
    localStorage.setItem('nailify-stars',JSON.stringify([...favorites]));
    filter();
  });
  one('#filters').onchange = filter;
  one('#layout').onclick = event => {
    const list = one('#cards').classList.toggle('list');
    event.target.textContent = list ? '网格视图' : '列表视图';
  };
  one('#selection').onsubmit = event => {
    const n = all('#cards input:checked').length;
    const limit = Number(event.currentTarget.dataset.limit);
    if (n<2 || n>limit) { event.preventDefault(); alert('请选择 2 至 '+limit+' 组带动画的实验。'); }
  };
  filter();
}
