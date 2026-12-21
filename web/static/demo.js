(() => {
'use strict';
const $ = id => document.getElementById(id);
const data = JSON.parse($('manifest').textContent);
const {assets, solvers, runs, averages, cases} = data;
const pack = $('pack') ? JSON.parse($('pack').textContent) : null;
if (pack) $('pack').remove();
const names = {multiscale:'Multiscale', tiled:'Tiled', joint_tiles:'Joint Tiles', stoa:'STOA', palette:'Palette'};
const photos = {butterfly:'蝴蝶',cat:'猫',street:'街景',ocean:'海洋',coffee:'咖啡',sunflower:'向日葵'};
const metrics = [
  ['ssim', '结构相似度', 'SSIM ↑', 4, '越接近 1，局部亮度、对比度和结构越相似。'],
  ['rgb_mse', '颜色均方误差', 'RGB MSE ↓', 2, '比较对应像素的 RGB 值，差异越小越好。'],
  ['objective', '参考代价', '参考代价 ↓', 0, '综合颜色与移动，距离的四次方会放大长距离跳动的代价。'],
  ['cumulative_mean_move_pixels', '累计位移', '累计位移 (px) ↓', 2, '从原图开始，累加到最后一个目标帧，再对所有源像素取平均。'],
  ['solve_seconds', '求解时间', '求解时间 (s) ↓', 2, '仅统计生成像素排列的耗时，动画渲染和 GIF 导出另计。']
];
const formats = metrics.map(([, , , n]) => new Intl.NumberFormat('en-US', {minimumFractionDigits:n,maximumFractionDigits:n}));
const fmt = (row,i) => formats[i].format(row[metrics[i][0]]);
const best = (rows,i) => solvers.reduce((a,b) => {
  const key = metrics[i][0];
  return (rows[a][key] - rows[b][key]) * (i ? -1 : 1) >= 0 ? a : b;
});
function button(parent, label, action) {
  const el = document.createElement('button');
  el.textContent = label;
  el.onclick = action;
  parent.append(el);
  return el;
}
function press(parent, index) {
  [...parent.children].forEach((btn,i) => btn.setAttribute('aria-pressed', i === index));
}
const tabs = document.querySelector('nav');
let tab = 0, solver = 'palette', lesson = 'multiscale', step = 0, metric = 0, six = false;
let playing = true, position = 0, lastTick = 0, actionOnly = false;
const intro = 2750, action = 4300, total = 8950;
const start = () => actionOnly ? intro : 0;
const duration = () => actionOnly ? action : total;
const bitmaps = new Map(), times = {}, rendered = new WeakMap();
for (const [name,asset] of Object.entries(assets)) {
  if (!asset.timeline) continue;
  let ms = 0;
  times[name] = asset.timeline[3].map(delay => { ms += delay; return ms; });
}
for (const key of solvers) {
  button($('methods'), names[key], () => choose(key));
  button($('explain-methods'), names[key], () => teach(key,0));
  const fig = document.createElement('figure');
  fig.innerHTML = '<div class="art waiting"><canvas width="108" height="144"></canvas></div><figcaption></figcaption>';
  fig.querySelector('canvas').id = 'vs-' + key;
  fig.querySelector('figcaption').textContent = names[key];
  $('five').append(fig);
}
function choose(key) {
  solver = key;
  $('chosen').textContent = names[key];
  press($('methods'),solvers.indexOf(key));
  readout();
  paint();
}
function readout() {
  const out = $('readout');
  out.classList.toggle('comparing',tab === 1);
  out.replaceChildren();
  for (let i=0; i<5; i++) {
    const cell = document.createElement('div'), label = document.createElement('span'), value = document.createElement('b');
    if (tab === 1) {
      const key = solvers[i];
      label.textContent = 'SSIM  ' + fmt(runs[key],0);
      value.textContent = '位移 ' + fmt(runs[key],3) + ' px';
      cell.classList.toggle('best',key === best(runs,3));
    } else {
      label.textContent = metrics[i][2];
      value.textContent = fmt(runs[solver],i);
      cell.title = metrics[i][4];
    }
    cell.append(label,value);
    out.append(cell);
  }
}
function show(section) {
  tab = section;
  press(tabs,tab);
  $('player').hidden = tab > 1;
  $('analysis').hidden = tab !== 2;
  $('principles').hidden = tab !== 3;
  $('triptych').hidden = $('methods').hidden = tab !== 0;
  $('five').hidden = $('mode-note').hidden = tab !== 1;
  $('headline').textContent = tab ? '五种求解器，同步对比' : '从向日葵到奶龙';
  $('subtitle').textContent = tab ? '观察轮廓清晰度和像素移动距离，拖动时间轴可对齐同一时刻。' : '15,552 个像素只换位置，保留原来的颜色。';
  lastTick = 0;
  if (tab < 2) { readout(); paint(); }
  if (tab === 2) analyze();
  if (tab === 3) teach(lesson, step);
}
[...tabs.children].forEach((btn,i) => btn.onclick = () => show(i));

// A GIF may merge repeated frames. Align every sheet by cumulative time.
function frameAt(key, ms) {
  const ends = times[key];
  let lo = 0, hi = ends.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (ms < ends[mid]) hi = mid;
    else lo = mid + 1;
  }
  return lo;
}
function draw(canvas, key, ms) {
  const picture = bitmaps.get(key);
  const frame = picture ? frameAt(key,ms) : -1;
  const token = key + '-' + frame;
  if (rendered.get(canvas) === token) return;
  rendered.set(canvas,token);
  canvas.parentElement.classList.toggle('waiting',!picture);
  const ctx = canvas.getContext('2d');
  if (!picture) { ctx.clearRect(0,0,canvas.width,canvas.height); return; }
  const [cols,w,h] = assets[key].timeline;
  ctx.drawImage(picture, frame % cols * w, Math.floor(frame / cols) * h, w,h,0,0,w,h);
}
function photo(canvas,key) {
  const image = bitmaps.get(key);
  if (!image || !canvas) return;
  const {width:w,height:h} = canvas;
  const s = Math.max(w/image.width,h/image.height);
  canvas.getContext('2d').drawImage(image,(w-image.width*s)/2,(h-image.height*s)/2,image.width*s,image.height*s);
}
function paint() {
  if (tab > 1) return;
  const t = start() + Math.min(position,duration()-1);
  if (!tab) {
    draw($('result'),solver,t);
    draw($('target'),'target',t-intro);
  } else {
    for (const key of solvers) draw($('vs-'+key),key,t);
  }
  const phase = t < 550 ? '原图' : t < intro ? '像素汇聚' : t < intro+action ? '奶龙大笑' : '返回原图';
  const frame = phase === '奶龙大笑' ? '目标帧 ' + (frameAt('target',t-intro)+1) + ' / 86' : '';
  if ($('phase').textContent !== phase) $('phase').textContent = phase;
  if ($('frame').textContent !== frame) $('frame').textContent = frame;
  $('clock').textContent = (position/1000).toFixed(2)+' / '+(duration()/1000).toFixed(2)+' s';
  $('seek').value = Math.round(position);
}
function tick(now) {
  if (playing && tab < 2 && !document.hidden && !$('loader').open && !$('shortcuts').open) {
    if (lastTick) position = (position + (now-lastTick)*Number($('speed').value)) % duration();
    lastTick = now;
    paint();
  } else lastTick = 0;
  requestAnimationFrame(tick);
}
function play(active) {
  playing = active;
  lastTick = 0;
  $('play').setAttribute('aria-label',playing ? '暂停' : '播放');
  $('play').querySelector('use').setAttribute('href', playing ? '#i-pause' : '#i-play');
}
function restart() { position = 0; play(true); paint(); }
function frameStep(direction) {
  play(false);
  const keys = tab === 1 ? solvers : [solver];
  const boundaries = [0];
  for (const key of keys) {
    for (const end of times[key]) {
      if (end > start() && end < start()+duration()) boundaries.push(end-start());
    }
  }
  boundaries.sort((a,b) => a-b);
  position = direction > 0 ? (boundaries.find(t => t>position) ?? 0)
    : (boundaries.reverse().find(t => t<position) ?? boundaries[0]);
  paint();
}
function mode(only) {
  if (only === actionOnly) return;
  actionOnly = only;
  press($('round').parentElement,only ? 1 : 0);
  $('seek').max = duration();
  restart();
}
document.addEventListener('visibilitychange', () => { lastTick = 0; });
$('round').onclick = () => mode(false);
$('laugh').onclick = () => mode(true);
$('restart').onclick = restart;
$('play').onclick = () => play(!playing);
$('next').onclick = () => frameStep(1);
$('prev').onclick = () => frameStep(-1);
$('seek').oninput = e => { play(false); position = Number(e.target.value); paint(); };

function analyze() {
  const scores = six ? averages : runs;
  const key = metrics[metric][0];
  const winner = best(scores,metric);
  const max = Math.max(...solvers.map(s => scores[s][key]));
  press($('suite'),six ? 1 : 0);
  press($('measures'),metric);
  $('condition').textContent = six ? '6 张照片 × 5 种求解器　·　64 × 64　·　16 个目标帧' : '向日葵　·　108 × 144　·　86 个目标帧';
  $('bars').replaceChildren();
  for (const s of solvers) {
    const row = document.createElement('div');
    row.className = 'row' + (winner === s ? ' best' : '');
    row.innerHTML = '<b></b><span class="track"><i></i></span><b></b>';
    row.firstChild.textContent = names[s];
    row.querySelector('i').style.width = (scores[s][key]/max*100)+'%';
    row.lastChild.textContent = fmt(scores[s],metric);
    $('bars').append(row);
  }
  const stat = metrics[metric][1];
  $('insight').textContent = names[winner] + ' 的' + (six?'平均':'') + stat + (metric===0?'最高。':metric===4?'最短。':'最低。') + metrics[metric][4];
  const table = document.createElement('table');
  const tr = table.insertRow();
  const headers = six ? [metrics[metric][2],...solvers.map(s=>names[s])] : ['求解器', ...metrics.map(m=>m[2])];
  for (const item of headers) {
    const th = document.createElement('th');
    th.textContent = item;
    tr.append(th);
  }
  for (const item of six ? Object.keys(cases) : solvers) {
    const row = table.insertRow(), cell = row.insertCell();
    if (six) {
      const c = document.createElement('canvas');
      c.width = c.height = 72;
      c.id = 'thumb-'+item;
      cell.append(c,photos[item] || item);
      photo(c,c.id);
    } else cell.textContent = names[item];
    for (let i=0;i<5;i++) {
      const col = row.insertCell();
      const records = six ? cases[item] : runs;
      const s = six ? solvers[i] : item, j = six ? metric : i;
      col.textContent = fmt(records[s],j);
      col.classList.toggle('best',s === best(records,j));
    }
  }
  $('table').replaceChildren(table);
}
metrics.forEach((m,i) => button($('measures'), m[2], () => { metric = i; analyze(); }));
[...$('suite').children].forEach((btn,i) => btn.onclick = () => { six = Boolean(i); analyze(); });

// Miniature illustrations explain the operations. They are not measured runs.
const lessons = {
  multiscale: ['多尺度匹配','先搬色块，再调整单个像素',
    '每 4 × 4 个像素组成一块。向日葵被分成 972 块，先用每块的平均颜色概括图像。',
    '在全图范围匹配色块，兼顾颜色和距离。用实际像素复核，代价下降才采用整块移动。',
    '再用 16 × 16 的窗口逐像素匹配，错开 8 格覆盖边界。最后结合前后帧，保留有益的像素交换。'],
  tiled: ['分块匹配','把大问题拆成小窗口',
    '从上一帧的排列出发，首帧从原图出发。将画面切成多个 16 × 16 的窗口。',
    '在每个窗口里，同时决定像素各自的去处。让颜色更接近目标，同时减少移动。',
    '将窗口平移 8 格，原来隔着边界的像素也能交换。再参考相邻帧细调。'],
  joint_tiles: ['跨尺度联合指派','先跨区移动，再跟随邻居',
    '在整张图上间隔取点。同组像素即使相隔较远，也有机会分配到对方的位置。',
    '再用错位窗口局部细调。前两轮用 12 × 12，之后用 8 × 8，交替向前、向后扫描。',
    '用上下左右四个邻居的平均移动预测落点。偏离预测会增加代价，长距离跳动还会受到四次方惩罚。'],
  stoa: ['时空联合指派','为整段轨迹重新选择像素',
    '先逐帧分配，再选取连续几帧。每条线是一段移动路线，圆点代表走这条路线的源像素。',
    '保持路线形状，计算沿途目标颜色的均值。同时考虑源像素接入起点和离开终点的距离。',
    '将源像素重新分给整段路线。段内移动距离不变，只需重新计算两端衔接，长跳会受到四次方惩罚。'],
  palette: ['结构感知匹配','兼顾颜色、轮廓和整段移动',
    '先检查原图和目标的颜色及数量能否对齐。统一色偏只用于查找，匹配成功就按距离分配同色像素。',
    '向日葵与奶龙的颜色分布不同，转为分块指派。除了颜色误差，也考虑局部的明暗结构和移动。',
    '再给完整轨迹重新分配源像素。只有结构相似度提高、颜色误差不增且移动代价受控，才接受调整。']
};
const colors = ['#76cbab','#ffd460','#ff916e'];
const ink = '#e9f4e9';
const label = (x,y,t,c=ink) => '<text x="'+x+'" y="'+y+'" fill="'+c+'" text-anchor="middle" font-size="20" font-weight="600">'+t+'</text>';
const line = (x,y,a,b,c=ink,w=2,dash='') => '<path d="M'+x+' '+y+'L'+a+' '+b+'" stroke="'+c+'" stroke-width="'+w+'" stroke-dasharray="'+dash+'" fill="none"/>';
const square = (x,y,w,c,stroke='none',sw=2) => '<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+w+'" rx="3" fill="'+c+'" stroke="'+stroke+'" stroke-width="'+sw+'"/>';
const dot = (x,y,r,c) => '<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+c+'"/>';
function paths(stage) {
  const grid = [[90,145,100,104],[195,202,223,179],[302,260,302,290]];
  const source = [2,0,1];
  let svg = '';
  const xs = [115,245,375,505];
  xs.forEach((x,i) => { svg += label(x,43,'第 '+(i+1)+' 帧') + line(x,66,x,330,'#678d7e',1,'5 6'); });
  grid.forEach((ys,k) => {
    const col = colors[stage===2?k:source[k]];
    ys.forEach((y,i) => {
      const x = xs[i];
      if (i) svg += line(xs[i-1],ys[i-1],x,y,col,5);
    });
    ys.forEach((y,i) => {
      const x = xs[i];
      if (stage>0) svg += dot(x,y,20,colors[k]) + dot(x,y,16,'#143e32');
      svg += dot(x,y,11,col);
    });
    if (stage>0) svg += square(30,ys[0]-14,28,colors[k]);
  });
  return svg;
}
function grids(kind,stage) {
  let svg = '';
  const joint = kind==='joint_tiles', coarse = kind==='multiscale', palette = kind==='palette';
  const from = [0,1,2,2,0,1,0,2,1], to = [0,1,0,1,2,1,2,0,2];
  const desc = coarse ? [['原始像素','块平均色'],['整块移动前','整块移动后'],['固定窗口','错位窗口']]
    : joint ? [['全图取点','同组交换'],['较大窗口','更小窗口'],['四邻域','预测落点']]
    : palette ? [['原图颜色','目标颜色'],['散乱排列','局部明暗结构'],[]]
    : [['上一帧','划分窗口'],['窗口内匹配前','窗口内匹配后'],['固定窗口','错位窗口']];
  for (let side=0;side<2;side++) {
    const ox = 25+side*330, oy = 83, n = 12, d = 20;
    svg += label(ox+120,46,desc[stage][side],side?colors[1]:ink);
    for (let y=0;y<n;y++) for (let x=0;x<n;x++) {
      const block = Math.floor(x/4)+Math.floor(y/4)*3;
      let value = (coarse && (stage>1 || (side && stage===1)) ? to : from)[block];
      if (coarse && !(stage===0 && side) && (x+y*2)%4===0) value = (value+1)%3;
      if (!coarse) {
        const local = 4*(y%4)+x%4;
        const index = side && stage===1 ? local : (local*7)%16;
        value = (Math.floor(index/6)+block)%3;
      }
      let fill = colors[value];
      if (joint) fill = !stage && x%4===1 && y%4===1 ? colors[((x-1)/4+(y-1)/4+side)%3] : '#4c7768';
      if (palette && !stage && side) fill = ['#fadc65','#fbca50','#916145'][value];
      svg += square(ox+x*d,oy+y*d,d-2,fill);
    }
    if (joint && stage===2) {
      const cx=ox+109,cy=oy+109;
      for (const [a,b] of [[-20,0],[20,0],[0,-20],[0,20]]) {
        svg += dot(cx+a,cy+b,8,colors[0])+line(cx+a,cy+b,cx+a+31,cy+b+18,ink,2);
      }
      svg+=dot(cx,cy,9,colors[1]);
      if (side) svg += line(cx,cy,cx+31,cy+18,colors[1],4) + dot(cx+31,cy+18,9,colors[1]);
    } else if (coarse || (!palette && (stage || (side && !joint)))) {
      const width = joint ? (side?80:120) : stage===2?120:80;
      const offset = stage===2 && side ? width/2 : 0;
      for (let a=width-offset;a<240;a+=width) {
        svg += line(ox+a-1,oy-2,ox+a-1,oy+240,'#12362d',5);
        svg += line(ox-2,oy+a-1,ox+240,oy+a-1,'#12362d',5);
      }
      const h = stage===2 && !side ? 0 : (offset || width);
      svg += square(ox+h,oy+h,width-2,'none','#fff',4);
    }
  }
  return svg+label(310,210,'→',colors[1]);
}
function teach(key,stage) {
  lesson = key;
  step = (stage+3)%3;
  press($('explain-methods'),solvers.indexOf(key));
  const [title,idea,...steps] = lessons[key];
  $('lesson-name').textContent = names[key]+'　/　'+title;
  $('idea').textContent = idea;
  $('steps').replaceChildren();
  steps.forEach((txt,i) => {
    const el = button($('steps'),txt,() => teach(key,i));
    const num = document.createElement('b');
    num.textContent = '0'+(i+1);
    el.prepend(num);
  });
  press($('steps'),step);
  $('advance').textContent = step===2 ? '回到第一步 ↺' : '下一步 →';
  const route = key==='stoa' || (key==='palette' && step===2);
  $('schema').innerHTML = '<svg viewBox="0 0 620 365" aria-hidden="true">'+
    (route ? paths(step) : grids(key,step))+'</svg>';
  $('legend').textContent = '原理示意　·　'+(route ? (step?'方块为沿途目标均色，圆点为源像素':'三种颜色代表三个源像素')
    : key==='palette' ? '颜色分布与局部排列'
    : key==='joint_tiles' ? ['高亮处属于同一采样组','从大窗口到小窗口','黄色为当前像素，绿色为邻居'][step]
    : step===2 ? '平移半个窗口，让边界像素相遇' : '缩小网格展示分块过程');
}
$('advance').onclick = () => teach(lesson,step+1);
$('example').onclick = () => { choose(lesson); show(0); restart(); };

async function fullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch {
    $('full').title = '浏览器限制了全屏，可按 F11';
  }
}
document.addEventListener('fullscreenchange',() => {
  const active = !!document.fullscreenElement;
  $('full').querySelector('use').setAttribute('href', active?'#i-shrink':'#i-expand');
  $('full').setAttribute('aria-label',active?'退出全屏':'全屏');
});
$('full').onclick = fullscreen;
$('keys').onclick = () => $('shortcuts').showModal();
document.addEventListener('keydown', e => {
  if (e.altKey || e.ctrlKey || e.metaKey || $('shortcuts').open || $('loader').open) return;
  const key = e.key.toLowerCase();
  if (key==='f') fullscreen();
  else if (key==='?') $('shortcuts').showModal();
  else if (/^[1-4]$/.test(key)) show(Number(key)-1);
  else if (e.target.tagName==='SELECT') return;
  else if (key==='r' && tab<2) restart();
  else if (key===' ' && tab<2) play(!playing);
  else if ((key==='arrowleft'||key==='arrowright') && tab!==2) {
    const dir = key==='arrowleft' ? -1 : 1;
    if (tab===3) teach(lesson,step+dir);
    else frameStep(dir);
  } else return;
  e.preventDefault();
});

// The same photo and five decoded sheets are shared across all views.
const all = Object.keys(assets);
const volume = all.reduce((sum,name) => sum + assets[name].size,0);
const loaded = {}, failures = new Set(), pending = new Set();
const thumbs = all.filter(k=>k.startsWith('thumb-'));
const groups = [['原图与目标动画',['source','target']], ...['palette',...solvers.filter(k=>k!=='palette')].map(k=>[names[k],[k]]),
  ['六图评测缩略图',thumbs]];
const checks = groups.map(([title]) => {
  const row = document.createElement('div');
  row.className = 'state';
  row.append(title,document.createElement('small'));
  $('checklist').append(row);
  return row;
});
let autoEnter = true, updatePending = false;
function report() {
  updatePending = false;
  const bytes = all.reduce((sum,k) => sum+(loaded[k]||0),0);
  const done = bitmaps.size === all.length;
  const failed = failures.size > 0;
  const percent = done ? 100 : Math.min(99,Math.floor(bytes*100/volume));
  $('percent').textContent = percent+'%';
  $('progress').value = bytes/volume;
  const size = n => (n/1e6).toFixed(1);
  $('volume').textContent = failed ? '部分资源未能加载。可重试或使用已就绪的内容。' :
    (pack ? '离线读取 ' : '已读取 ') + size(bytes)+' / '+size(volume)+' MB　·　'+(done?'全部就绪':'正在准备图像');
  $('status').className = done ? 'ready' : failed ? 'failed' : '';
  $('status').querySelector('span').textContent = done ? (pack?'离线就绪':'全部就绪') : failed ? '加载异常' : '准备中 '+percent+'%';
  groups.forEach(([,keys],i) => {
    const ready = keys.every(k=>bitmaps.has(k));
    const failed = keys.some(k=>failures.has(k));
    checks[i].className = 'state '+(ready?'ready':failed?'failed':'');
    checks[i].lastChild.textContent = ready?'已就绪':failed?'加载失败':keys.some(k=>pending.has(k))?'准备中':'等待';
  });
  $('retry').hidden = !failed;
  const playable = bitmaps.has('target') && bitmaps.has('source') && solvers.some(k=>bitmaps.has(k));
  $('enter').disabled = !playable;
  $('enter').textContent = !playable ? '等待首组动画' : !autoEnter ? '返回演示' : done ? '进入演示' : '先看已就绪的动画';
  if (done && autoEnter) {
    $('loader').close();
    autoEnter = false;
    restart();
  }
}
function progress(key,bytes) {
  loaded[key] = bytes;
  if (!updatePending) {
    updatePending = true;
    requestAnimationFrame(report);
  }
}
async function readBlob(key) {
  const {file,size} = assets[key];
  if (pack) {
    const raw = atob(pack[file]), bytes = new Uint8Array(raw.length);
    for (let i=0;i<raw.length;i++) bytes[i] = raw.charCodeAt(i);
    progress(key,bytes.length);
    return new Blob([bytes],{type:file.endsWith('.png')?'image/png':'image/jpeg'});
  }
  const url = '/demo/files/'+file;
  // Only content-addressed public samples go into this optional cache.
  let cache;
  try {
    cache = await caches.open('nailify-demo-v1');
    const hit = await cache.match(url);
    if (hit) {
      const blob = await hit.blob();
      if (blob.size===size) { progress(key,size); return blob; }
    }
  } catch { cache = null; }
  const controller = new AbortController();
  let timer;
  const watch = () => {
    clearTimeout(timer);
    timer = setTimeout(() => controller.abort(),30000);
  };
  watch();
  try {
    const response = await fetch(url,{signal:controller.signal});
    if (!response.ok) throw new Error('HTTP '+response.status);
    const reader = response.body.getReader();
    let count=0;
    const parts = [];
    while (true) {
      const {value,done} = await reader.read();
      if (done) break;
      watch();
      parts.push(value);
      count += value.byteLength;
      progress(key,count);
    }
    if (count!==size) throw new Error('Incomplete image');
    const blob = new Blob(parts,{type:response.headers.get('Content-Type')});
    if (cache) cache.put(url,new Response(blob)).catch(()=>{});
    return blob;
  } finally { clearTimeout(timer); }
}
async function decode(blob) {
  if (window.createImageBitmap) {
    try { return await createImageBitmap(blob); } catch { /* fall back to <img> */ }
  }
  const img = new Image();
  img.src = URL.createObjectURL(blob);
  try { await img.decode(); return img; }
  finally { URL.revokeObjectURL(img.src); }
}
async function prepare(key) {
  if (pending.has(key) || bitmaps.has(key)) return;
  pending.add(key);
  failures.delete(key);
  progress(key,0);
  try {
    const bitmap = await decode(await readBlob(key));
    bitmaps.set(key,bitmap);
    if (pack) delete pack[assets[key].file];
    if (!assets[key].timeline) photo($(key),key);
    paint();
  } catch (err) {
    failures.add(key);
    if (!pack && window.caches) {
      caches.open('nailify-demo-v1').then(cache=>cache.delete('/demo/files/'+assets[key].file)).catch(()=>{});
    }
    console.warn('Demo resource failed',key,err);
  } finally { pending.delete(key); report(); }
}
async function load() {
  await Promise.all(['source','target','palette',...thumbs].map(prepare));
  for (const key of solvers) await prepare(key);
}
$('status').onclick = () => {
  $('dismiss').textContent = '关闭';
  report();
  $('loader').showModal();
};
$('loader').onclose = () => { autoEnter = false; lastTick = 0; };
$('retry').onclick = () => [...failures].forEach(prepare);
$('dismiss').onclick = () => { if (autoEnter) show(2); $('loader').close(); };
$('enter').onclick = () => {
  if (!bitmaps.has(solver)) choose(solvers.find(k=>bitmaps.has(k)));
  $('loader').close();
  if (autoEnter) restart();
};
choose(solver);
$('loader').showModal();
requestAnimationFrame(tick);
load();
})();
