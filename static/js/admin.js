(() => {
  const root = document.documentElement;
  const toggle = document.getElementById('themeToggle');
  const saved = localStorage.getItem('pixelvault-admin-theme');
  const preferred = saved || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  root.dataset.theme = preferred;
  toggle?.addEventListener('click', () => {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    localStorage.setItem('pixelvault-admin-theme', root.dataset.theme);
  });
  const date = document.getElementById('todayLabel');
  date.textContent = new Intl.DateTimeFormat(undefined, {month:'short',day:'numeric',year:'numeric'}).format(new Date());
  const fmt = n => Number(n || 0).toLocaleString();
  const ago = iso => {
    const ms = Date.now() - new Date(iso).getTime();
    if (!Number.isFinite(ms)) return '—';
    const mins = Math.max(0, Math.floor(ms / 60000));
    if (mins < 1) return 'Just now'; if (mins < 60) return `${mins} min ago`;
    const hrs = Math.floor(mins / 60); if (hrs < 24) return `${hrs} hr ago`;
    return `${Math.floor(hrs / 24)} day ago`;
  };
  function drawChart(items) {
    const svg = document.getElementById('activityChart');
    const width = 760, height = 230, left = 42, right = 12, top = 12, bottom = 30;
    const plotW = width-left-right, plotH = height-top-bottom;
    const max = Math.max(5, ...items.flatMap(x => [x.visits, x.images, x.texts])) * 1.18;
    const x = i => left + (items.length < 2 ? plotW/2 : i*plotW/(items.length-1));
    const y = v => top + plotH - (v/max)*plotH;
    const series = [{key:'visits',color:'#1a73e8'},{key:'images',color:'#16a765'},{key:'texts',color:'#f29900'}];
    let markup = '';
    for(let i=0;i<5;i++){const yy=top+i*plotH/4;markup += `<line class="chart-gridline" x1="${left}" y1="${yy}" x2="${width-right}" y2="${yy}"/><text class="chart-label" x="${left-8}" y="${yy+4}" text-anchor="end">${Math.round(max*(4-i)/4)}</text>`;}
    series.forEach(s => {
      const pts=items.map((d,i)=>`${x(i)},${y(d[s.key])}`).join(' ');
      if(items.length) markup += `<polyline class="chart-line" stroke="${s.color}" points="${pts}"/>`;
    });
    const stride=Math.max(1,Math.ceil(items.length/7));
    items.forEach((d,i)=>{if(i%stride===0||i===items.length-1){const label=new Date(d.date+'T00:00:00').toLocaleDateString(undefined,{month:'short',day:'numeric'});markup+=`<text class="chart-label" x="${x(i)}" y="${height-7}" text-anchor="middle">${label}</text>`;}});
    svg.innerHTML=markup || '<text x="380" y="110" text-anchor="middle" class="chart-placeholder">No activity recorded yet.</text>';
  }
  async function load(days=7) {
    try {
      const res=await fetch(`/admin/api/stats?days=${days}`,{headers:{'Accept':'application/json'}});
      if(res.status===401){location.href='/admin/login';return;}
      if(!res.ok) throw new Error('Could not load analytics');
      const d=await res.json();
      document.getElementById('visitorCount').textContent=fmt(d.visitors);
      document.getElementById('imageCount').textContent=fmt(d.image_encryptions);
      document.getElementById('textCount').textContent=fmt(d.text_encryptions);
      document.getElementById('visitorSub').textContent=`${fmt(d.all_time_visits)} visits all time`;
      drawChart(d.daily);
      const list=document.getElementById('recentActivity');
      if(!d.recent.length){list.innerHTML='<p class="empty-state">No activity yet. Use the public PixelVault tools to generate real dashboard data.</p>';}
      else list.innerHTML=d.recent.map(item=>{
        const icon=item.kind.startsWith('image')?'▧':item.kind.startsWith('text')?'▤':'♙';
        return `<div class="recent-item"><span class="recent-icon">${icon}</span><div><strong>${item.label}</strong><small>Recorded event · no content stored</small></div><span class="recent-time">${ago(item.time)}</span></div>`;
      }).join('');
      document.getElementById('lastRefresh').textContent=new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
    } catch(err) {
      document.getElementById('recentActivity').innerHTML='<p class="empty-state">Analytics could not be loaded. Refresh the page and check the server.</p>';
    }
  }
  document.querySelectorAll('[data-days]').forEach(btn=>btn.addEventListener('click',()=>{
    document.querySelectorAll('[data-days]').forEach(b=>b.classList.toggle('selected',b===btn)); load(Number(btn.dataset.days));
  }));
  document.querySelectorAll('[data-local]').forEach(a=>a.addEventListener('click',e=>{
    e.preventDefault(); document.querySelector(a.dataset.local==='users'?'#users':'#settings')?.scrollIntoView({behavior:'smooth'});
  }));
  load();
})();
