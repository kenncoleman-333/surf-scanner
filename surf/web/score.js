// The same surf rules as surf/score.py, so the page can re-score as you drag.
// tests/test_page.py runs both on the same forecast and fails if they differ.
const lerp=(x,p)=>{if(x<=p[0][0])return p[0][1];for(let i=1;i<p.length;i++)if(x<=p[i][0]){const[a,b]=p[i-1],[c,d]=p[i];return b+(d-b)*(x-a)/(c-a)}return p[p.length-1][1]};
const med=a=>{const s=[...a].sort((x,y)=>x-y),n=s.length;return n?(s[(n-1)>>1]+s[n>>1])/2:0};
const mode=a=>{const c={};for(const x of a)c[x]=(c[x]||0)+1;let b='',m=0;for(const k of Object.keys(c).sort())if(c[k]>m){b=k;m=c[k]}return b};
const half=x=>Math.floor(x*2+.5)/2;
function rules(C,beaches,opt){
 const W=C.wind,Z=C.size,E=C.evenness,L=C.likelihood,N=C.window,F=N.first_hour,H=N.last_hour,max=opt.max??Z.max,min=opt.min??Z.flat;
 const top=[Z.stars[0],Z.stars[1],[max-(Z.max-Z.sweet_high),5],[max,Z.stars[3][1]]];
 const cls=(b,s,d)=>{if(s<W.glassy_below)return'glassy';const a=Math.abs(((d-beaches[b].f)%360+360)%360-180);const off=a;for(const k in W.angles)if(off<=W.angles[k])return k;return'onshore'};
 const clean=(c,s)=>c=='glassy'||((c=='offshore'||c=='cross-off')&&s<=W.clean_max);
 const hour=(f,c,s,ev)=>{
  if(f<min)return[0,'too small'];if(f>max)return[0,'too big'];
  if(s>W.any_nogo||(c=='onshore'&&s>W.onshore_nogo))return[0,'too windy'];
  const w=lerp(s,W.stars[c])/5,t=ev**E.power;
  if(f<Z.sweet_low)return clean(c,s)?[Math.min(lerp(f,Z.small_stars)/5,w*t),'']:[0,'small and not clean'];
  return[lerp(f,top)/5*w*t,'']};
 const lead=b=>(C.travel.get_ready_min+C.travel.suit_up_min+(opt.drive?.[b]??(opt.start=='home'?beaches[b].home:beaches[b].base)))/60;
 const floor=opt.floor??(opt.start=='home'?C.travel.floor_home:C.travel.floor_base);
 // day: {c, dawn, last}, waves: [[face mm],[even x1000]], winds: [[speed x10],[direction]]
 const score=(b,day,waves,winds)=>{const k=opt.scale??1,n=H-F+1,a=Math.ceil(Math.max(day.dawn[b],floor+lead(b))-1e-9),last=day.last[b],st=[],wins={},hs=Array.from({length:n},()=>[]),wy=hs.map(()=>[]),why=[];
  for(const w of waves)for(const v of winds){const S=[],Y=[];
   for(let i=0;i<n;i++){const s=v[0][i]/10,r=hour(w[0][i]/1000*k,cls(b,s,v[1][i]),s,w[1][i]/1000);S.push(r[0]);Y.push(r[1]);hs[i].push(r[0]);wy[i].push(r[1])}
   let best=0;for(const l of N.lengths)for(let h=Math.max(a,F);h<=Math.min(last-l,H-l);h++){const g=S.slice(h-F,h-F+l+1);if(Math.min(...g)>0){const q=g.reduce((x,y)=>x+y,0)/g.length+.005*l;(wins[h+'-'+(h+l)]??=[]).push(q);best=Math.max(best,q)}}
   st.push(Math.min(5,half(best*5)));if(!best)why.push(mode(Y.filter(Boolean))||'no window long enough')}
  const share=st.length?st.filter(x=>x>=L.good_stars).length/st.length:0,p=Math.min(L.cap,day.c*share+(1-day.c)*L.base),raw=med(st),s=half(raw),sum=x=>wins[x].reduce((m,q)=>m+q,0);
  const ks=Object.keys(wins).sort((x,y)=>sum(y)-sum(x)||parseInt(x)-parseInt(y));
  return{b,s,raw,p:Math.floor(p*20+.5)*5,share,win:s&&ks[0]?ks[0].split('-').map(Number):null,why:mode(why),hs:hs.map(med),wy:wy.map(mode),a,last,n:[waves.length,winds.length]}};
 return{cls,clean,hour,lead,floor,score,min,max,low:Z.sweet_low,high:max-(Z.max-Z.sweet_high),F,H}}
if(typeof module!='undefined')module.exports={rules};
