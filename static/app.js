const $=s=>document.querySelector(s);
const h=(t,a={},...k)=>{const e=document.createElement(t);for(const[n,v]of Object.entries(a)){if(v==null||v===false)continue;if(n==='class')e.className=v;else if(n.startsWith('on'))e.addEventListener(n.slice(2),v);else e.setAttribute(n,v===true?'':v)}e.append(...k.flat(Infinity).filter(x=>x!=null&&x!==false));return e};
const mount=(el,...k)=>el.replaceChildren(...k.flat(Infinity).filter(x=>x!=null&&x!==false));
const pad=n=>String(n).padStart(2,'0'), ymd=d=>`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
const dateOf=s=>new Date(s.slice(0,10)+'T12:00:00'), money=n=>'$'+(Number.isInteger(n)?n:n.toFixed(2));
const fmtDate=(s,o={weekday:'short',day:'numeric',month:'short'})=>dateOf(s).toLocaleDateString(undefined,o);
const api=async(u,b)=>{const r=await fetch(u,b?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}:undefined);const x={ok:r.ok,status:r.status,d:await r.json().catch(()=>null)};
  if(r.status===401&&me&&u!=='/api/login'&&!u.startsWith('/api/admin')){me=null;OB=null;nextPath=location.pathname;go('/signin',true)}return x};
const err=r=>typeof(r.d&&r.d.detail)==='string'?r.d.detail:'Something went wrong. Please check your input.';
let tt;const toast=(m,bad)=>{const t=$('#toast');t.textContent=m;t.className='toast show'+(bad?' bad':'');clearTimeout(tt);tt=setTimeout(()=>t.className='toast',4200)};
const ask=(title,text,ok='Confirm')=>new Promise(res=>{const d=$('#dlgConfirm');$('#cTitle').textContent=title;$('#cText').textContent=text;$('#cOk').textContent=ok;d.returnValue='';d.addEventListener('close',()=>res(d.returnValue==='ok'),{once:true});d.showModal()});

let CFG={version:'',showcase:true},adminOK=false,offerCount=0,mineTimer=null,cdTimer=null,me=null,shop=null,OB=null,nextPath=null,authMode='signin',ownTab='day',ownDay=ymd(new Date()),hStaff=null,slotTok=0;
let sel={svc:null,staff:null,day:ymd(new Date()),time:null,done:null};
const isOwner=()=>!!(me&&me.business_slug);

/* ---------- routing ---------- */
const PAGES={'/':'Home','/signin':'Auth','/register':'Reg','/appointments':'Mine','/calendar':'Own','/setup':'Setup','/admin':'Admin'};
function go(path,replace){history[replace?'replaceState':'pushState'](null,'',path);if(!replace){scrollTo(0,0);if(path==='/')$('#q').value=''}return render()}
document.addEventListener('click',e=>{const a=e.target.closest('a[data-nav]');if(a&&!e.ctrlKey&&!e.metaKey&&e.button===0){e.preventDefault();go(a.getAttribute('href'))}});
addEventListener('popstate',render);
async function render(){
  const p=location.pathname.replace(/(.)\/$/,'$1'),m=p.match(/^\/b\/([a-z0-9-]+)$/);const view=m?'Shop':(PAGES[p]||'Home');
  if((view==='Mine'||view==='Own'||view==='Setup')&&!me){nextPath=p;return go('/signin',true)}
  if((view==='Own'||view==='Setup')&&!isOwner())return go('/',true);
  if((view==='Auth'||view==='Reg')&&me)return go(isOwner()?'/calendar':'/',true);
  document.querySelectorAll('[data-view]').forEach(s=>s.hidden=s.dataset.view!==view);
  renderHeader();
  ({Admin:loadAdmin,Home:loadShops,Shop:()=>openShop(m&&m[1]),Auth:drawAuth,Reg:()=>{if(!$('#rTz').value)try{$('#rTz').value=Intl.DateTimeFormat().resolvedOptions().timeZone}catch(e){}},Mine:loadMine,Own:loadOwner,Setup:loadSetup})[view]();
  document.title=({Home:'Slot Saver',Shop:(shop?shop.name+' – ':'')+'Slot Saver',Auth:'Sign in – Slot Saver',Reg:'Register your business – Slot Saver',Mine:'My appointments – Slot Saver',Own:'Calendar – Slot Saver',Setup:'Shop setup – Slot Saver',Admin:'Admin – Slot Saver'})[view];
}
function renderHeader(){const p=location.pathname;if(p==='/admin'){mount($('#hdr'),h('span',{class:'logo'},h('i',{},'\u2713'),'Slot Saver admin'),h('div',{class:'acct'},adminOK&&h('button',{class:'btn sm',onclick:adminOut},'Sign out')));return}const L=(t,href,on)=>h('a',{href,'data-nav':true,'aria-current':on?'page':null},t);
  mount($('#hdr'),h('a',{class:'logo',href:'/','data-nav':true},h('i',{},'\u2713'),'Slot Saver'),
   h('nav',{class:'links','aria-label':'Main'},L('Find a shop','/',p==='/'||p.startsWith('/b/')),me&&h('a',{href:'/appointments','data-nav':true,'aria-current':p==='/appointments'?'page':null},'My appointments',offerCount>0&&h('span',{class:'badge','aria-label':offerCount+' waitlist offer'},offerCount)),isOwner()&&L('Calendar','/calendar',p==='/calendar'),isOwner()&&L('Shop setup','/setup',p==='/setup')),
   h('div',{class:'acct'},me?[h('span',{class:'av','aria-hidden':'true'},me.name[0].toUpperCase()),h('span',{class:'nm muted'},me.name),h('button',{class:'btn sm',onclick:signOut},'Sign out')]
     :[h('a',{class:'btn sm',href:'/signin','data-nav':true},'Sign in'),h('a',{class:'btn sm primary',href:'/register','data-nav':true},'For businesses')]))}
async function signOut(){await api('/api/logout',{});me=null;OB=null;offerCount=0;toast('Signed out');go('/')}

/* ---------- home ---------- */
let shopsAll=[];
async function loadShops(){const r=await api('/api/businesses');shopsAll=r.d||[];drawShops()}
function drawShops(){const q=$('#q').value.trim().toLowerCase(),l=shopsAll.filter(s=>s.name.toLowerCase().includes(q));
  mount($('#shops'),l.length?l.map(s=>h('a',{class:'shop',href:'/b/'+s.slug,'data-nav':true},h('span',{class:'avatar'},s.name[0].toUpperCase()),h('span',{class:'shop-name'},s.name),h('span',{class:'go'},'Book \u2192'))):h('p',{class:'empty',style:'grid-column:1/-1'},q?'No shops match your search.':'No shops yet. Be the first to register one.'))}
$('#q').oninput=drawShops;

/* ---------- shop & booking ---------- */
async function openShop(slug){
  if(!shop||shop.slug!==slug){shop=null;sel={svc:null,staff:null,day:ymd(new Date()),time:null,done:null};
    $('#shopBody').hidden=true;$('#shopMissing').hidden=true;const r=await api('/api/business?slug='+slug);
    if(!r.ok){$('#shopMissing').hidden=false;return}shop=r.d;sel.svc=shop.services[0]?.id||null}
  $('#shopMissing').hidden=true;$('#shopBody').hidden=false;document.title=shop.name+' \u2013 Slot Saver';drawShop()}
function drawShop(){$('#shopName').textContent=shop.name;$('#shopMeta').textContent=`Times are shown in the shop's timezone (${shop.timezone})`;
  mount($('#svcs'),shop.services.length?shop.services.map(s=>h('button',{class:'opt','aria-pressed':String(sel.svc===s.id),onclick:()=>{sel.svc=s.id;sel.time=null;sel.done=null;drawShop()}},
    h('span',{class:'nm'},s.name),h('span',{class:'muted'},s.duration_min+' min'),h('span',{class:'pr'},money(s.price)))):h('p',{class:'muted'},'This shop has not added any services yet.'));
  mount($('#staff'),[{id:null,name:'Any available'},...shop.staff].map(s=>h('button',{class:'chip','aria-pressed':String(sel.staff===s.id),onclick:()=>{sel.staff=s.id;sel.time=null;sel.done=null;drawShop()}},
    s.id&&h('span',{class:'av',style:'width:24px;height:24px;font-size:12px'},s.name[0].toUpperCase()),s.name)));
  const days=[];for(let i=0;i<14;i++){const d=new Date();d.setDate(d.getDate()+i);days.push(d)}
  mount($('#days'),days.map(d=>h('button',{class:'day','aria-pressed':String(ymd(d)===sel.day),'aria-label':d.toDateString(),onclick:()=>{sel.day=ymd(d);sel.time=null;sel.done=null;drawShop()}},h('span',{},d.toLocaleDateString(undefined,{weekday:'short'})),h('b',{},d.getDate()),h('span',{},d.toLocaleDateString(undefined,{month:'short'})))));
  $('#day').value=sel.day;loadSlots();drawSummary();drawWaitPanel()}
async function loadSlots(){const tok=++slotTok,box=$('#slots');if(!sel.svc){mount(box);return}
  const r=await api(`/api/slots?service_id=${sel.svc}&day=${sel.day}`+(sel.staff?`&staff_id=${sel.staff}`:''));if(tok!==slotTok)return;
  mount(box,r.ok&&r.d.length?r.d.map(s=>h('button',{class:'slot','aria-pressed':String(sel.time===s.time),onclick:()=>{sel.time=s.time;sel.done=null;loadSlots();drawSummary()}},s.time)):h('p',{class:'muted',style:'grid-column:1/-1'},'No free times on this day. Try another date or barber.'))}
$('#day').onchange=e=>{if(!e.target.value)return;sel.day=e.target.value;sel.time=null;sel.done=null;drawShop()};
function drawSummary(){const svc=shop.services.find(s=>s.id===sel.svc),st=shop.staff.find(s=>s.id===sel.staff),box=$('#sum');
  if(sel.done){const d=sel.done;mount(box,h('div',{class:'ok'},h('div',{class:'tick','aria-hidden':'true'},'\u2713'),h('h2',{style:'margin-bottom:6px'},"You're booked!"),
    h('p',{style:'margin:0'},`${d.service} with ${d.staff_name}`),h('p',{class:'muted',style:'margin:4px 0 14px'},`${fmtDate(d.start_at,{weekday:'long',day:'numeric',month:'long'})} at ${d.start_at.slice(11)}`),
    h('p',{class:'muted'},'Demo booking: nobody is expecting you, and no real email is sent.'),
    h('button',{class:'btn block',style:'margin-bottom:8px',onclick:()=>{sel.done=null;sel.time=null;drawShop()}},'Book another'),h('a',{class:'btn primary block',href:'/appointments','data-nav':true},'My appointments')));return}
  const dl=h('dl',{},...[['Service',svc?svc.name:'\u2014'],['Barber',st?st.name:'Any available'],['Date',fmtDate(sel.day)],['Time',sel.time||'\u2014'],['Price',svc?money(svc.price):'\u2014']].map(([a,b])=>h('div',{},h('dt',{},a),h('dd',{},b))));
  mount(box,dl,me?[h('button',{class:'btn primary block',disabled:!sel.time||!svc,onclick:book},'Confirm appointment'),h('p',{class:'muted',style:'margin:10px 0 0;text-align:center'},`Booking as ${me.name}`),
      sel.time&&h('div',{style:'text-align:center'},h('button',{class:'linkbtn',onclick:race,title:'Sends two bookings for this slot at the same instant'},'Demo: send two bookings at once'))]
    :[h('button',{class:'btn primary block',onclick:()=>{nextPath=location.pathname;go('/signin')}},'Sign in to book'),h('p',{class:'muted',style:'margin:10px 0 0;text-align:center'},'You need a free account to book.')])}
const bookBody=()=>({service_id:sel.svc,staff_id:sel.staff,start_at:`${sel.day} ${sel.time}`});
async function book(){const svc=shop.services.find(s=>s.id===sel.svc),r=await api('/api/appointments',bookBody());
  if(r.ok){sel.done={...r.d,service:svc.name};drawSummary();toast('Appointment booked')}
  else{toast(r.status===409?'That time was just taken. Please pick another.':err(r),true);if(r.status===409)sel.time=null;drawSummary()}loadSlots()}
async function race(){const rs=await Promise.all([1,2].map(()=>api('/api/appointments',bookBody())));
  toast(rs.map((r,i)=>`Request ${'AB'[i]}: ${r.ok?'booked':r.status===409?'rejected (slot taken)':'error'}`).join('   |   '));sel.time=null;drawSummary();loadSlots()}

/* ---------- accounts ---------- */
function drawAuth(){const c=authMode==='create';$('#wAck').hidden=!c;$('#mSignin').setAttribute('aria-pressed',String(!c));$('#mCreate').setAttribute('aria-pressed',String(c));$('#wName').hidden=!c;$('#aGo').textContent=c?'Create account':'Sign in';$('#aPass').autocomplete=c?'new-password':'current-password';$('#aErr').textContent=''}
$('#mSignin').onclick=()=>{authMode='signin';drawAuth()};$('#mCreate').onclick=()=>{authMode='create';drawAuth()};
async function signedIn(r,box){if(!r.ok){$(box).textContent=err(r);return}me=r.d;OB=null;pollOffers();$('#aPass').value=$('#rPass').value='';const to=nextPath||(isOwner()?'/calendar':'/');nextPath=null;toast('Welcome, '+me.name);go(to,true)}
$('#fAuth').onsubmit=async e=>{e.preventDefault();const c=authMode==='create';
  if(c&&!$('#aAck').checked){$('#aErr').textContent='Please tick the box to confirm you understand this is a demo site.';return}
  signedIn(await api(c?'/api/register':'/api/login',{email:$('#aEmail').value,password:$('#aPass').value,name:$('#aName').value,demo_ack:$('#aAck').checked}),'#aErr')};
$('#fReg').onsubmit=async e=>{e.preventDefault();
  if(!$('#rAck').checked){$('#rErr').textContent='Please tick the box to confirm you understand this is a demo site.';return}
  signedIn(await api('/api/register-business',{demo_ack:true,business_name:$('#rBiz').value,timezone:$('#rTz').value,name:$('#rName').value,email:$('#rEmail').value,password:$('#rPass').value}),'#rErr')};

/* ---------- customer: my appointments ---------- */
const dateChip=s=>h('div',{class:'date'},h('b',{},dateOf(s).getDate()),h('span',{},fmtDate(s,{month:'short'})));
async function loadMine(){clearInterval(cdTimer);clearTimeout(mineTimer);
  const [r,w]=await Promise.all([api('/api/my-appointments'),api('/api/my-waitlist')]);if(!r.ok)return;const list=r.d,wl=w.ok?w.d:[],box=$('#mine');
  mineTimer=setTimeout(()=>{if(location.pathname==='/appointments')loadMine()},15000);drawWaitlist(wl,list.length>0);
  if(!list.length){mount(box,!wl.length&&h('div',{class:'card empty'},h('h2',{},'No appointments yet'),h('p',{},'When you book, your appointments will show up here.'),h('a',{class:'btn primary',href:'/','data-nav':true},'Find a shop')));return}
  const row=a=>h('div',{class:'item'+(a.status==='booked'?'':' off')},dateChip(a.start_at),h('div',{class:'body'},h('b',{},a.service_name+' with '+a.staff_name),h('span',{class:'muted'},`${a.business_name} \u00b7 ${fmtDate(a.start_at)}, ${a.start_at.slice(11)}\u2013${a.end_at.slice(11)}`)),
    a.status==='booked'?h('button',{class:'btn sm danger',onclick:async()=>{if(!await ask('Cancel this appointment?',`${a.service_name} on ${fmtDate(a.start_at)} at ${a.start_at.slice(11)}.`,'Cancel appointment'))return;
      const c=await api(`/api/appointments/${a.id}/cancel`,{});toast(c.ok?'Appointment cancelled':err(c),!c.ok);loadMine()}},'Cancel'):h('span',{class:'pill'},'Cancelled'));
  const act=list.filter(a=>a.status==='booked'),off=list.filter(a=>a.status!=='booked');
  mount(box,act.length?act.map(row):h('p',{class:'muted'},'No active appointments.'),off.length>0&&h('h2',{style:'margin:26px 0 12px'},'Cancelled'),off.map(row))}

/* ---------- owner: calendar ---------- */
async function ownerShop(){if(isOwner()&&(!OB||OB.slug!==me.business_slug)){const r=await api('/api/business?slug='+me.business_slug);OB=r.d}return OB}
async function loadOwner(){await ownerShop();if(!OB)return;[['tDay','day'],['tUp','up'],['tWl','wl']].forEach(([id,k])=>$('#'+id).setAttribute('aria-pressed',String(ownTab===k)));
  $('#ownDay').hidden=ownTab!=='day';$('#ownUp').hidden=ownTab!=='up';$('#ownWl').hidden=ownTab!=='wl';ownTab==='day'?drawDay():ownTab==='up'?drawUpcoming():drawOwnerWaitlist()}
$('#tDay').onclick=()=>{ownTab='day';loadOwner()};$('#tUp').onclick=()=>{ownTab='up';loadOwner()};$('#tWl').onclick=()=>{ownTab='wl';loadOwner()};
const setDay=d=>{ownDay=d;drawDay()};const shiftDay=n=>{const d=dateOf(ownDay);d.setDate(d.getDate()+n);setDay(ymd(d))};
$('#prev').onclick=()=>shiftDay(-1);$('#next').onclick=()=>shiftDay(1);$('#today').onclick=()=>setDay(ymd(new Date()));$('#oday').onchange=e=>e.target.value&&setDay(e.target.value);
const PX=64;
async function drawDay(){$('#dLabel').textContent=fmtDate(ownDay,{weekday:'long',day:'numeric',month:'long'});$('#oday').value=ownDay;
  const r=await api('/api/day?day='+ownDay);if(!r.ok||!OB)return;
  const mins=ts=>ts.slice(0,10)<ownDay?0:ts.slice(0,10)>ownDay?1440:+ts.slice(11,13)*60+ +ts.slice(14,16);
  const items=[...r.d.appointments.filter(a=>a.status==='booked').map(a=>({s:a.staff_id,a:mins(a.start_at),b:mins(a.end_at),ap:a})),...r.d.time_off.map(o=>({s:o.staff_id,a:mins(o.start_at),b:mins(o.end_at),o})),...(r.d.holds||[]).map(x=>({s:x.staff_id,a:mins(x.start_at),b:mins(x.end_at),hold:x}))];
  const from=Math.min(8,...items.map(i=>Math.floor(i.a/60))),to=Math.max(19,...items.map(i=>Math.ceil(i.b/60))),H=(to-from)*PX;
  if(!OB.staff.length){mount($('#grid'),h('p',{class:'empty'},'Add staff in Shop setup to see the calendar.'));return}
  const col=s=>h('div',{class:'dcol',style:`height:${H}px`},items.filter(i=>i.s===s.id).map(i=>{const top=(i.a-from*60)/60*PX,ht=Math.max((i.b-i.a)/60*PX-2,24);
    if(i.hold)return h('div',{class:'evt hold',style:`top:${top}px;height:${ht}px`},h('b',{},'Held for '+i.hold.customer_name),ht>40&&h('div',{},'waitlist offer'));
    return i.ap?h('button',{class:'evt',style:`top:${top}px;height:${ht}px`,onclick:()=>openAppt(i.ap)},h('b',{},i.ap.start_at.slice(11)+' '+i.ap.service_name),ht>40&&h('div',{},i.ap.customer_name)):
      h('div',{class:'evt blk',style:`top:${top}px;height:${ht}px`},h('b',{},i.o.reason||'Blocked'),ht>40&&h('div',{},i.o.start_at.slice(11)+'\u2013'+i.o.end_at.slice(11)))}));
  const g=h('div',{class:'g',style:`grid-template-columns:56px repeat(${OB.staff.length},minmax(150px,1fr))`},h('div',{class:'hd',style:'border-left:0'}),OB.staff.map(s=>h('div',{class:'hd'},s.name)),
    h('div',{class:'tcol',style:`height:${H}px`},Array.from({length:to-from},(_,i)=>h('span',{style:`top:${i*PX+4}px`},pad(from+i)+':00'))),OB.staff.map(col));
  mount($('#grid'),g,!items.length&&h('p',{class:'muted',style:'padding:12px 16px;margin:0;border-top:1px solid var(--line)'},'No appointments on this day.'))}
function openAppt(a){$('#apTitle').textContent=a.service_name;mount($('#apBody'),...[['Customer',a.customer_name],['Barber',a.staff_name],['Date',fmtDate(a.start_at,{weekday:'long',day:'numeric',month:'long'})],['Time',a.start_at.slice(11)+'\u2013'+a.end_at.slice(11)]].map(([k,v])=>h('div',{class:'row'},h('span',{class:'muted'},k),h('b',{},v))));
  $('#apCancel').onclick=async()=>{$('#dlgAppt').close();if(!await ask('Cancel this appointment?',`${a.customer_name}, ${fmtDate(a.start_at)} at ${a.start_at.slice(11)}. They will be notified.`,'Cancel appointment'))return;
    const c=await api(`/api/appointments/${a.id}/cancel`,{});toast(c.ok?'Appointment cancelled':err(c),!c.ok);loadOwner()};$('#dlgAppt').showModal()}
$('#apClose').onclick=()=>$('#dlgAppt').close();
async function drawUpcoming(){const r=await api('/api/owner/upcoming');if(!r.ok)return;
  mount($('#ownUp'),r.d.length?r.d.map(a=>h('div',{class:'item'},dateChip(a.start_at),h('div',{class:'body'},h('b',{},`${a.service_name} with ${a.staff_name}`),h('span',{class:'muted'},`${a.customer_name} \u00b7 ${fmtDate(a.start_at)}, ${a.start_at.slice(11)}\u2013${a.end_at.slice(11)}`)),
    h('button',{class:'btn sm',onclick:()=>{ownDay=a.start_at.slice(0,10);ownTab='day';loadOwner()}},'View day'),
    h('button',{class:'btn sm danger',onclick:async()=>{if(!await ask('Cancel this appointment?',`${a.customer_name}, ${fmtDate(a.start_at)} at ${a.start_at.slice(11)}.`,'Cancel appointment'))return;
      const c=await api(`/api/appointments/${a.id}/cancel`,{});toast(c.ok?'Appointment cancelled':err(c),!c.ok);drawUpcoming()}},'Cancel'))):h('div',{class:'card empty'},h('h2',{},'No upcoming appointments'),h('p',{},'New bookings will appear here.')))}
$('#blockBtn').onclick=()=>{const s=$('#bStaff');mount(s,OB.staff.map(x=>h('option',{value:x.id},x.name)));$('#bDate').value=ownDay;$('#bErr').textContent='';$('#dlgBlock').showModal()};
$('#bClose').onclick=()=>$('#dlgBlock').close();
$('#fBlock').onsubmit=async e=>{e.preventDefault();const d=$('#bDate').value,r=await api('/api/timeoff',{staff_id:+$('#bStaff').value,start_at:`${d} ${$('#bFrom').value}`,end_at:`${d} ${$('#bTo').value}`,reason:$('#bWhy').value.trim()||'Blocked'});
  if(!r.ok){$('#bErr').textContent=err(r);return}$('#dlgBlock').close();$('#bWhy').value='';toast('Time blocked');ownDay=d;drawDay()};

/* ---------- owner: shop setup ---------- */
async function loadSetup(){OB=null;await ownerShop();if(!OB)return;$('#setupShop').textContent=OB.name;
  const list=(box,items,label,path)=>mount($(box),items.length?items.map(i=>h('div',{class:'row'},h('span',{},label(i)),h('button',{class:'btn sm danger',onclick:async()=>{
    if(!await ask('Remove '+i.name+'?','Customers can no longer book it. Existing appointments are kept.','Remove'))return;const x=await api(`${path}/${i.id}/remove`,{});toast(x.ok?i.name+' removed':err(x),!x.ok);loadSetup()}},'Remove'))):h('p',{class:'muted',style:'margin:0'},'None yet.'));
  list('#svcList',OB.services,s=>h('span',{},h('b',{},s.name),h('span',{class:'muted'},`  \u00b7  ${s.duration_min} min  \u00b7  ${money(s.price)}`)),'/api/owner/services');list('#staffList',OB.staff,s=>s.name,'/api/owner/staff');
  if(!OB.staff.some(s=>s.id===hStaff))hStaff=OB.staff[0]?.id||null;
  mount($('#hChips'),OB.staff.map(s=>h('button',{class:'chip','aria-pressed':String(s.id===hStaff),onclick:()=>{hStaff=s.id;loadSetup()}},s.name)));loadHours()}
async function loadHours(){const box=$('#hrs');$('#saveHrs').hidden=!hStaff;if(!hStaff){mount(box,h('p',{class:'muted',style:'grid-column:1/-1'},'Add a staff member first.'));return}
  const r=await api(`/api/owner/staff/${hStaff}/hours`);if(!r.ok)return;
  mount(box,['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map((d,i)=>[h('label',{for:'hr'+i,class:'muted'},d),h('input',{id:'hr'+i,value:r.d[i],placeholder:'Closed'})]))}
$('#saveHrs').onclick=async()=>{const r=await api(`/api/owner/staff/${hStaff}/hours`,{hours:[0,1,2,3,4,5,6].map(i=>$('#hr'+i).value)});toast(r.ok?'Working hours saved':err(r),!r.ok)};
$('#fSvc').onsubmit=async e=>{e.preventDefault();const r=await api('/api/owner/services',{name:$('#nsName').value,duration_min:+$('#nsDur').value,price:+$('#nsPrice').value});
  if(r.ok){$('#nsName').value='';toast('Service added');loadSetup()}else toast(err(r),true)};
$('#fStaff').onsubmit=async e=>{e.preventDefault();const r=await api('/api/owner/staff',{name:$('#nfName').value});if(r.ok){$('#nfName').value='';toast('Staff member added');loadSetup()}else toast(err(r),true)};

/* ---------- site admin (private page at /admin) ---------- */
async function loadAdmin(){const r=await api('/api/admin/overview');adminOK=r.ok;renderHeader();$('#adLogin').hidden=adminOK;$('#adDash').hidden=!adminOK;if(!adminOK)return;
  const o=r.d;mount($('#adStats'),[['Accounts',o.accounts],['Shops',o.shops],['Hidden shops',o.suspended_shops],['Disabled accounts',o.disabled_accounts],['Booked appointments',o.booked]].map(([k,v])=>h('div',{class:'card stat'},h('b',{},v),h('span',{class:'muted'},k))));
  const [s,a]=await Promise.all([api('/api/admin/shops'),api('/api/admin/accounts')]);
  mount($('#adShops'),(s.d||[]).map(x=>h('div',{class:'item'+(x.suspended?' off':'')},h('div',{class:'body'},h('b',{},x.name),h('span',{class:'muted'},`/b/${x.slug} \u00b7 ${x.owner_email} \u00b7 ${x.services} services, ${x.staff} staff, ${x.booked} booked`)),
    !!x.suspended&&h('span',{class:'pill'},'Hidden'),h('button',{class:'btn sm'+(x.suspended?'':' danger'),onclick:async()=>{if(!x.suspended&&!await ask('Hide '+x.name+'?','The shop disappears from the list and cannot be booked. You can restore it later.','Hide shop'))return;
      const z=await api(`/api/admin/shops/${x.id}/suspend`,{value:!x.suspended});toast(z.ok?'Done':err(z),!z.ok);loadAdmin()}},x.suspended?'Restore':'Hide'))));
  mount($('#adAccts'),(a.d||[]).map(x=>h('div',{class:'item'+(x.disabled?' off':'')},h('div',{class:'body'},h('b',{},x.name),h('span',{class:'muted'},`${x.email} \u00b7 ${x.role}`)),
    !!x.disabled&&h('span',{class:'pill'},'Disabled'),h('button',{class:'btn sm'+(x.disabled?'':' danger'),onclick:async()=>{if(!x.disabled&&!await ask('Disable '+x.email+'?','They are signed out and cannot sign in until you enable the account again.','Disable account'))return;
      const z=await api(`/api/admin/accounts/${x.id}/disable`,{value:!x.disabled});toast(z.ok?'Done':err(z),!z.ok);loadAdmin()}},x.disabled?'Enable':'Disable'))))}
$('#fAdmin').onsubmit=async e=>{e.preventDefault();const r=await api('/api/admin/login',{username:$('#adUser').value,password:$('#adPass').value,code:$('#adCode').value});
  $('#adPass').value=$('#adCode').value='';if(!r.ok){$('#adErr').textContent=r.status===429?'Too many failed attempts. Please try again later.':err(r);return}$('#adErr').textContent='';loadAdmin()};
async function adminOut(){await api('/api/admin/logout',{});adminOK=false;$('#adUser').value='';loadAdmin()}

/* ---------- waitlist ---------- */
function drawWaitPanel(){const box=$('#wl');if(!shop||!shop.services.length){mount(box);return}
  mount(box,h('div',{class:'wlbox'},h('div',{},h('b',{},'Not the time you wanted?'),h('p',{class:'muted',style:'margin:2px 0 0'},'Join the waitlist. If someone cancels, we hold the time for you for 15 minutes.')),h('button',{class:'btn',onclick:openWait},'Join the waitlist')))}
function openWait(){if(!me){nextPath=location.pathname;go('/signin');return}
  const svc=shop.services.find(s=>s.id===sel.svc),st=shop.staff.find(s=>s.id===sel.staff);
  $('#wInfo').textContent=`${svc?svc.name:''} \u00b7 ${st?st.name:'Any barber'} \u00b7 ${fmtDate(sel.day)}`;$('#wErr').textContent='';$('#dlgWait').showModal()}
$('#wClose').onclick=()=>$('#dlgWait').close();
$('#fWait').onsubmit=async e=>{e.preventDefault();const r=await api('/api/waitlist',{service_id:sel.svc,staff_id:sel.staff,day:sel.day,from_time:$('#wFrom').value,to_time:$('#wTo').value});
  if(!r.ok){$('#wErr').textContent=err(r);return}$('#dlgWait').close();toast("You're on the waitlist. Track it under My appointments.")};
function drawWaitlist(wl,hasAppts){const box=$('#wlist');if(!wl.length){mount(box);return}const cds=[];
  const waiting=w=>h('div',{class:'item'},dateChip(w.day),h('div',{class:'body'},h('b',{},`${w.service_name} \u00b7 ${w.staff_name}`),h('span',{class:'muted'},`${w.business_name} \u00b7 ${fmtDate(w.day)}, start between ${w.from} and ${w.to} \u00b7 #${w.position} in line`)),
    h('span',{class:'pill'},'Waiting'),h('button',{class:'btn sm danger',onclick:async()=>{if(!await ask('Leave the waitlist?','You will no longer be offered times for this request.','Leave waitlist'))return;
      const x=await api(`/api/waitlist/${w.id}/leave`,{});toast(x.ok?'You left the waitlist':err(x),!x.ok);loadMine();pollOffers()}},'Leave'));
  const offered=w=>{const until=Date.now()+w.offer.seconds_left*1000,cd=h('b',{class:'cd'});cds.push([cd,until]);
    return h('div',{class:'item offer'},dateChip(w.offer.start_at),h('div',{class:'body'},h('b',{},'A time opened up!'),h('span',{},`${w.service_name} with ${w.offer.staff_name}, ${fmtDate(w.offer.start_at)} at ${w.offer.start_at.slice(11)}`),h('span',{class:'muted'},'Held for you for ',cd)),
      h('button',{class:'btn primary sm',onclick:()=>respondOffer(w,true)},'Accept'),h('button',{class:'btn sm',onclick:()=>respondOffer(w,false)},'No thanks'))};
  mount(box,h('h2',{style:'margin:0 0 12px'},'Waitlist'),wl.map(w=>w.status==='offered'?offered(w):waiting(w)),hasAppts&&h('h2',{style:'margin:26px 0 12px'},'Appointments'));
  const tick=()=>cds.forEach(([el,until])=>{const s=Math.max(0,Math.round((until-Date.now())/1000));el.textContent=`${Math.floor(s/60)}:${pad(s%60)}`;if(s===0&&!el.dataset.done){el.dataset.done='1';setTimeout(loadMine,1500)}});
  tick();cdTimer=setInterval(tick,1000)}
async function respondOffer(w,accept){
  if(!accept&&!await ask('No thanks?','The next person in line gets this time. You stay on the waitlist for other times.','No thanks'))return;
  const r=await api(`/api/waitlist/${w.id}/${accept?'accept':'decline'}`,{});
  toast(r.ok?(accept?`Booked with ${r.d.staff_name} at ${r.d.start_at.slice(11)}. See you then!`:'Offer declined'):err(r),!r.ok);loadMine();pollOffers()}
async function pollOffers(){if(!me)return;const r=await api('/api/my-waitlist');if(!r.ok)return;const n=r.d.filter(e=>e.status==='offered').length;
  if(n>offerCount)toast('A time opened up from your waitlist! Open My appointments to claim it.');if(n!==offerCount){offerCount=n;renderHeader()}}
async function drawOwnerWaitlist(){const r=await api('/api/owner/waitlist');if(!r.ok)return;
  mount($('#ownWl'),r.d.length?r.d.map(w=>h('div',{class:'item'},dateChip(w.day),h('div',{class:'body'},h('b',{},`${w.customer_name} \u00b7 ${w.service_name}`),h('span',{class:'muted'},`${w.staff_name} \u00b7 ${fmtDate(w.day)}, start between ${w.from} and ${w.to} \u00b7 #${w.position} in line`)),
    h('span',{class:'pill'},w.status==='offered'?`Offer pending (${w.offer.start_at.slice(11)})`:'Waiting'))):h('div',{class:'card empty'},h('h2',{},'Nobody is waiting'),h('p',{},'When a time is taken, customers can join the waitlist and are offered cancelled times automatically.')))}

(async()=>{const c=await api('/api/config');if(c.ok)CFG=c.d;$('#banner').hidden=!CFG.showcase;$('#ver').textContent='v'+CFG.version;me=(await api('/api/me')).d;render();pollOffers();setInterval(pollOffers,20000)})();
