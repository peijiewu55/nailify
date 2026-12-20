(() => {
  const [averages,cases] = JSON.parse(document.getElementById('stats').textContent);
  const fields = ['target','side','crop','frames','seed','motion_weight','sweeps','close_loop','benchmark_sha256','target_sha256'];
  const condition = row => JSON.stringify([row.suite,...fields.map(k=>row[k])]);
  const names = {ssim:'SSIM ↑',rgb_mse:'RGB MSE ↓',objective:'参考代价 ↓',cumulative_mean_move_pixels:'累计移动 px ↓',solve_seconds:'求解 s ↓'};
  const metrics = Object.keys(names);
  const select = document.getElementById('condition'), measure = document.getElementById('measure');
  const groups = [...new Set(averages.map(condition))];
  groups.sort((a,b)=>averages.filter(r=>condition(r)===b).length-averages.filter(r=>condition(r)===a).length);
  for (const key of groups) {
    const r = averages.find(a=>condition(a)===key);
    const label = [r.target, +r.side ? r.side+'² '+r.crop : '原生',r.frames+' 帧',r.seed,'权重 '+r.motion_weight,r.sweeps+' 轮',r.close_loop==='True'?'闭环':'开环',r.benchmark_sha256.slice(0,6)].join(' · ');
    select.add(new Option((r.suite ? '内置六图 · ' : '本机 · ')+label,key));
  }
  metrics.forEach(k=>measure.add(new Option(names[k],k)));
  const palette = ['#28775f','#c28c14','#b65a46','#446eab','#894d90'];
  function node(parent,tag,text) {
    const el = document.createElement(tag);
    if (text!==undefined) el.textContent=text;
    parent.append(el);
    return el;
  }
  function table(id,labels,rows) {
    const parent = document.getElementById(id);
    parent.replaceChildren();
    const t=node(parent,'table'), head=node(t,'tr');
    labels.forEach(label=>node(head,'th',label));
    rows.forEach(row=>{
      const tr=node(t,'tr');
      row.forEach(cell=>{
        const td=node(tr,'td',cell.value??cell);
        if (cell.tint!==undefined) td.style.backgroundColor='rgba(46,139,97,'+cell.tint+')';
      });
    });
  }
  const format = (v,k) => v==='' || v==null ? '—' : Number(v).toLocaleString('zh-CN',{maximumFractionDigits:k==='ssim'?4:2});
  function render() {
    const data = averages.filter(r=>condition(r)===select.value);
    const versions = data.map(r=>data.filter(x=>x.solver===r.solver).length>1?r.solver+' '+r.solver_sha256.slice(0,6):r.solver);
    table('summary',['求解器','共同样例',...Object.values(names)],data.map((r,i)=>[versions[i],r.samples,...metrics.map(k=>format(r[k],k))]));
    const records = cases.filter(r=>condition(r)===select.value);
    const k = measure.value;
    const values = records.map(r=>+r[k]);
    function normalized(v,list) {
      const low = Math.min(...list), high = Math.max(...list);
      return high===low ? 0.5 : (v-low)/(high-low);
    }
    table('heat',['原图',...versions],[...new Set(records.map(r=>r.source))].map(source=>[source,...data.map(method=>{
      const r = records.find(x=>x.source===source && x.solver===method.solver && (!x.solver_sha256 || x.solver_sha256===method.solver_sha256));
      if (!r) return '—';
      const strength=normalized(+r[k],values);
      return {value:format(r[k],k),tint:0.06+0.38*(k==='ssim'?strength:1-strength)};
    })]));
    const plots = document.getElementById('plots');
    plots.replaceChildren();
    if (!Number(data[0].samples)) {node(plots,'p','本组暂无共同样例。'); return;}
    function chart(label) {
      const area=node(plots,'article');
      area.className='panel';
      node(area,'h3',label);
      return area;
    }
    const series=key=>data.map(r=>Number(r[key]));
    for (const key of ['ssim','cumulative_mean_move_pixels','solve_seconds','objective']) {
      const area=chart(names[key]), list=series(key);
      const lo=Math.min(...list,0),hi=Math.max(...list,0);
      list.forEach((v,i)=>{
        const row=node(area,'div');
        row.className='bar';
        node(row,'span',versions[i]);
        const track=node(row,'div'),fill=node(track,'b');
        fill.style.background=palette[i%palette.length];
        fill.style.marginLeft=(Math.min(0,v)-lo)/(hi-lo||1)*100+'%';
        fill.style.width=Math.abs(v)/(hi-lo||1)*100+'%';
        node(row,'strong',format(v,key));
      });
    }
    for (const radar of [false,true]) {
      const box=chart(radar?'组内相对表现 · 越外越好':'累计移动与 SSIM');
      const canvas=node(box,'canvas');
      canvas.width=920;canvas.height=520;
      const ctx=canvas.getContext('2d');
      ctx.scale(2,2);
      ctx.font='13px system-ui';
      ctx.fillStyle='#41514a';
      ctx.strokeStyle='#c6d0c6';
      const point=(j,r)=>[230+Math.sin(j*Math.PI*2/5)*r,132-Math.cos(j*Math.PI*2/5)*r];
      if (radar) {
        ctx.textAlign='center';
        metrics.forEach((key,j)=>ctx.fillText(names[key].split(' ')[0],...point(j,115)));
        for (const radius of [30,60,90]) {
          ctx.beginPath();metrics.forEach((_,j)=>ctx.lineTo(...point(j,radius)));ctx.closePath();ctx.stroke();
        }
      } else {
        ctx.strokeRect(54,20,375,193);
        ctx.fillText('累计移动 (px) →',193,253);
        ctx.fillText('SSIM ↑',4,13);
        for (let i=0;i<=4;i++) {
          const x=series('cumulative_mean_move_pixels'),y=series('ssim');
          ctx.fillText((Math.min(...x)+(Math.max(...x)-Math.min(...x))*i/4).toFixed(1),60+88*i,232);
          ctx.fillText((Math.min(...y)+(Math.max(...y)-Math.min(...y))*i/4).toFixed(3),4,206-i*43);
        }
      }
      data.forEach((r,i)=>{
        ctx.fillStyle=ctx.strokeStyle=palette[i%palette.length];
        ctx.beginPath();
        if (radar) {
          metrics.forEach((key,j)=>{
            const value=normalized(+r[key],series(key));
            ctx.lineTo(...point(j,12+78*(key==='ssim'?value:1-value)));
          });
          ctx.closePath();ctx.lineWidth=2;ctx.stroke();
        } else {
          const x=normalized(+r.cumulative_mean_move_pixels,series('cumulative_mean_move_pixels'));
          const y=normalized(+r.ssim,series('ssim'));
          ctx.arc(69+x*352,202-y*172,6,0,2*Math.PI);ctx.fill();
        }
        node(box,'span','● '+versions[i]+'  ').style.color=palette[i%palette.length];
      });
    }
  }
  select.onchange=measure.onchange=render;
  render();
})();
