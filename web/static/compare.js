(() => {
  const get = id => document.getElementById(id);
  const figures = [...document.querySelectorAll('[data-key]')];
  const slider = get('timeline');
  let clips = [], tick = 0, duration = 0, playing = false, last = 0, generation = 0;
  async function decode(figure) {
    const response = await fetch('/frames/'+figure.dataset.key+'/'+get('mode').value+'.gif');
    if (!response.ok) throw Error('读取 GIF 失败');
    const [cols,width,height,delays] = JSON.parse(response.headers.get('X-Timeline'));
    const bitmap = await createImageBitmap(await response.blob());
    let end = 0;
    const times = delays.map(delay => {const start=end; end+=delay; return start;});
    return {canvas:figure.querySelector('canvas'), bitmap, width, height, cols, times, end};
  }
  function show(ms) {
    if (!clips.length) return;
    tick = Math.min(duration,Math.max(ms,0));
    slider.value = tick;
    let frame;
    clips.forEach((clip,k) => {
      const {width,height,bitmap,cols,canvas,times} = clip;
      const i = times.findLastIndex(t => t<=tick);
      if (!k) frame = i+1;
      if (i === clip.last) return;
      clip.last = i;
      canvas.getContext('2d').drawImage(bitmap, i%cols*width, Math.floor(i/cols)*height, width,height,0,0,width,height);
    });
    get('clock').textContent = (tick/1000).toFixed(2)+' / '+(duration/1000).toFixed(2)+' s · 第 '+frame+' 帧';
  }
  function play(enabled) {
    playing = enabled && clips.length>0;
    last = performance.now();
    get('pause').textContent = playing ? '暂停' : '播放';
  }
  function animate(now) {
    if (playing) {
      show((tick+Math.max(0, now-last))%duration);
      last = now;
    }
    requestAnimationFrame(animate);
  }
  async function load() {
    const current = ++generation;
    play(false);
    clips.forEach(c => c.bitmap.close());
    clips = [];
    get('clock').textContent = '正在解码动画…';
    try {
      const result = await Promise.all(figures.map(decode));
      if (generation !== current) return result.forEach(c => c.bitmap.close());
      clips = result;
      clips.forEach(c => {c.canvas.width=c.width; c.canvas.height=c.height;});
      duration = Math.max(...clips.map(c=>c.end));
      slider.max = duration;
      show(0);
      play(true);
    } catch (error) { get('clock').textContent = '动画加载失败，请刷新重试。'; }
  }
  function step(direction) {
    if (!clips.length) return;
    play(false);
    const times = clips[0].times;
    const i = times.findLastIndex(t=>t<=tick);
    show(times[Math.max(0, Math.min(times.length-1, i+direction))]);
  }
  slider.oninput = () => {play(false); show(Number(slider.value));};
  get('prev').onclick = () => step(-1);
  get('next').onclick = () => step(1);
  get('restart').onclick = () => {show(0); play(true);};
  get('pause').onclick = () => play(!playing);
  get('mode').onchange = load;
  load();
  requestAnimationFrame(animate);
  for (const row of document.querySelectorAll('tbody tr')) {
    const cells = [...row.querySelectorAll('td')];
    const values = cells.map(c=>c.dataset.value===''?null:Number(c.dataset.value));
    const valid = values.filter(v=>v!==null);
    const best = row.textContent.includes('↑') ? Math.max(...valid) : Math.min(...valid);
    cells.forEach((cell,i) => {
      if (values[i]===null) return;
      if (values[i]===best) cell.classList.add('best');
      if (i && values[0]) {
        const delta = 100*(values[i]-values[0])/Math.abs(values[0]);
        cell.append(' ('+(delta>0?'+':'')+delta.toFixed(1)+'%)');
      }
    });
  }
})();
