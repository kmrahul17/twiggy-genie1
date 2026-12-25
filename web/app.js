'use strict';
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e};
const show=(id,on)=>$(id).classList.toggle('hidden',!on);
const money=n=>'₹'+Number(n||0).toLocaleString('en-IN');
const label=s=>String(s||'').replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase());
let voiceCfg={enabled:false,max_seconds:25,max_audio_bytes:2097152},voiceBusy=false,recorder=null,micStream=null,recordTimer=null,playing=null,audioUrl=null,speakingButton=null;
let token=sessionStorage.getItem('twiggy_token'),profile=null,mode='demo',catalog=null,busy=false,cartEditing=false,activeOrder=null,trackingAbort=null,trackingMessage=null,trackingState=null,activeSelection=null,coords={},toastTimer;
function toast(s){$('toast').textContent=s;show('toast',true);clearTimeout(toastTimer);toastTimer=setTimeout(()=>show('toast',false),4000)}
async function api(path,method='GET',body){const r=await fetch(path,{method,headers:{...(token?{Authorization:'Bearer '+token}:{}),...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Please check your inputs.');return d}
async function stream(path,body,onEvent,signal){const r=await fetch(path,{method:body?'POST':'GET',headers:{Authorization:'Bearer '+token,...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{}),signal});if(!r.ok)throw Error('Request failed ('+r.status+')');const reader=r.body.getReader(),decoder=new TextDecoder();let buf='';while(true){const {value,done}=await reader.read();if(done)break;buf+=decoder.decode(value,{stream:true});let boundary;while((boundary=buf.indexOf('\n\n'))>=0){const frame=buf.slice(0,boundary);buf=buf.slice(boundary+2);for(const line of frame.split('\n'))if(line.startsWith('data: '))onEvent(JSON.parse(line.slice(6)))}}}
const dietNames={veg:'Vegetarian',nonveg:'Non-vegetarian',jain:'Jain',eggetarian:'Eggetarian'};
function profileFrom(root=document){return {city:root.querySelector('#city').value,diet:root.querySelector('#diet').value,budget:Number(root.querySelector('#budget').value),allergens:[...root.querySelectorAll('#allergens input:checked')].map(e=>e.value),address:root.querySelector('#address').value,...coords}}
function populate(root=document,p={}){const city=root.querySelector('#city');city.replaceChildren(...catalog.cities.map(x=>{let o=el('option','',x);o.value=x;return o}));city.value=p.city||'Bengaluru';root.querySelector('#diet').value=p.diet||'veg';root.querySelector('#budget').value=p.budget||500;root.querySelector('#address').value=p.address||'';const a=root.querySelector('#allergens');a.replaceChildren(...catalog.allergens.map(x=>{const l=el('label'),i=el('input');i.type='checkbox';i.value=x;i.checked=(p.allergens||[]).includes(x);l.append(i,document.createTextNode(label(x)));return l}))}
function setMode(m){mode=m;document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('active',t.dataset.mode===m));show('credentials',m!=='demo');show('prefs',m!=='login');$('email').required=m!=='demo';$('password').required=m!=='demo';$('budget').required=m!=='login';$('start').textContent=m==='login'?'Log in':m==='signup'?'Create account':'Meet Genie';$('authError').textContent=''}
document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>setMode(t.dataset.mode));
$('locationBtn').onclick=()=>{if(!navigator.geolocation)return toast('Location unavailable');$('locationNote').textContent='Locating…';navigator.geolocation.getCurrentPosition(p=>{coords={lat:p.coords.latitude,lng:p.coords.longitude};$('locationNote').textContent='Location recorded for ETA'},()=>{$('locationNote').textContent='Using city centre for ETA'})};
$('authForm').onsubmit=async e=>{e.preventDefault();$('start').disabled=true;try{const data=mode==='demo'?await api('/api/eval/token','POST',profileFrom()):await api('/api/auth/'+mode,'POST',{email:$('email').value,password:$('password').value,...(mode==='signup'?{profile:profileFrom()}: {})});token=data.token;sessionStorage.setItem('twiggy_token',token);await enter()}catch(e){$('authError').textContent=e.message}finally{$('start').disabled=false}};
function renderProfile(){const p=$('profileSummary');p.replaceChildren(el('strong','',dietNames[profile.diet]),el('div','muted',profile.city+' · '+money(profile.budget)+' budget'));const tags=el('div','profile-tags');for(const a of profile.allergens)tags.append(el('span','tag warn','No '+label(a)));if(!profile.allergens.length)tags.append(el('span','tag','No saved allergies'));p.append(tags);$('cityBadge').textContent=profile.city}
async function enter(){profile=await api('/api/profile');show('authScreen',false);show('workspace',true);show('logout',true);show('mobileMenu',true);show('mobileCart',true);renderProfile();renderCart(await api('/api/cart'));try{voiceCfg=await api('/api/voice')}catch{}setVoiceStatus(voiceCfg.enabled?'Sarvam voice · Recordings are sent to Sarvam for transcription. Review before sending.':'Browser voice · Review your transcript before sending.');const orders=await api('/api/orders');const ongoing=orders.find(o=>!['DELIVERED','CANCELLED'].includes(o.status));const latest=ongoing||orders[0];if(latest)track(latest.order_id,latest)}
$('logout').onclick=()=>{sessionStorage.removeItem('twiggy_token');location.reload()};
function invalidatePreview(){
  show('confirmActions',false);
  document.querySelectorAll('.order-preview:not(.stale)').forEach(p=>{
    p.classList.add('stale');
    p.querySelector('.preview-status').textContent='Previous preview · Review your current cart before ordering.';
  });
}
function renderCart(c){
  if(!c||!c.ok)return;
  const items=c.items||[],count=items.reduce((s,i)=>s+i.quantity,0);
  for(const id of ['cartCount','mobileCount']){$(id).textContent=count;show(id,count>0)}
  $('mobileCart').setAttribute('aria-label','Open cart · '+count+' items');
  const list=$('cartItems');list.replaceChildren();show('cartTotals',items.length>0);
  $('reviewCart').disabled=busy||cartEditing||!!c.blocked;$('clearCart').disabled=busy||cartEditing;updateChoices(c);
  $('safetyCard').classList.toggle('blocked',!!c.blocked);
  $('safetyIcon').textContent=c.blocked?'!':'✓';
  $('safetyTitle').textContent=c.blocked?'Draft needs attention':items.length?'Menu checks passed':'Safety checks';
  $('safetyText').textContent=c.blocked?(c.block_reason||'Resolve the conflicting restriction before trying to order.'):'Diet, listed allergens and availability are checked. Cross-contact is not verified.';
  if(!items.length){
    const empty=el('div','empty'),icon=el('div','bag-icon');
    icon.setAttribute('aria-hidden','true');
    const title=el('strong','','Your cart is empty');
    const hint=el('p','empty-hint',c.blocked?'Clear the draft to start a new request.':activeOrder?'Track your order above the chat.':'Ask Genie for a meal to start your order.');
    const start=el('button','outline empty-action','Find a meal');
    start.type='button';if(c.blocked){start.textContent='Clear draft';start.onclick=()=>{closeDrawers();send('clear cart')}}else start.onclick=()=>{closeDrawers();$('message').focus()};
    empty.append(icon,title,hint,start);list.append(empty);
  }
  for(const i of items){
    const line=el('div','cartline'),left=el('div');
    left.append(el('strong','',i.name),el('small','',i.restaurant_name));
    const q=el('div','qty');
    for(const delta of [-1,1]){
      if(delta===1)q.append(el('span','',i.quantity));
      const b=el('button','',delta===-1?'−':'+');b.type='button';
      b.setAttribute('aria-label',(delta===1?'Increase quantity of ':'Decrease quantity of ')+i.name);
      b.disabled=busy||cartEditing||(delta===1&&i.quantity>=100);
      b.onclick=async()=>{
        if(busy||cartEditing)return;
        cartEditing=true;$('send').disabled=true;$('reviewCart').disabled=true;
        document.querySelectorAll('.qty button,.dish-choice').forEach(x=>x.disabled=true);
        $('confirmYes').disabled=true;$('confirmNo').disabled=true;
        let updated=c;
        try{
          const out=await api('/api/cart','POST',{dish_id:i.id,quantity:i.quantity+delta,operation:'set'});
          if(out.ok){updated=out;invalidatePreview();toast(out.items?.length?'Cart updated. Review your order when ready.':'Cart is empty.')}
          else toast(out.message);
        }catch(e){toast(e.message)}
        finally{
          cartEditing=false;$('send').disabled=false;$('confirmYes').disabled=false;$('confirmNo').disabled=false;renderCart(updated);
        }
      };q.append(b);
    }
    left.append(q);line.append(left,el('strong','price',money(i.line_total)));list.append(line);
  }
  $('subtotal').textContent=money(c.subtotal);$('total').textContent=money(c.total);$('eta').textContent=c.eta_minutes+' min';
  const explicit=c.policy?.max_total,cap=explicit??c.default_budget??profile?.budget??500;
  $('budgetLabel').textContent=explicit?'Requested budget':'Default budget';$('budgetAmount').textContent=money(c.total)+' / '+money(cap);
  $('budgetProgress').value=Math.min(100,c.total/cap*100);
  $('budgetProgress').classList.toggle('over-budget',c.total>cap);
  $('budgetWarning').replaceChildren();
  if(c.blocked)$('budgetWarning').append(el('p','warning','Checkout blocked. Change or clear your draft.'));
  if(c.over_budget||c.high_value)$('budgetWarning').append(el('p','warning','Additional approval needed: '+(c.high_value?'high-value order':'above default budget')));
}
$('clearCart').onclick=()=>{if(!busy&&!cartEditing){closeDrawers();send('clear cart')}};
$('reviewCart').onclick=()=>{if(!busy&&!cartEditing){closeDrawers();send('Review cart')}};
function scroll(){const m=$('messages');m.scrollTop=m.scrollHeight}
function newAgent(){const wrap=el('div','agentmessage'),content=el('div','agentcontent'),body=el('div','bubble','Checking your request…'),trace=el('details','trace');trace.hidden=true;trace.append(el('summary','','Tool activity'));content.append(el('div','agentname','Genie'),trace,body);wrap.append(el('div','agentbadge','✳'),content);$('messages').append(wrap);return {content,body,trace}}
function traceRow(t,node){node.hidden=false;node.open=true;const row=el('div','trace-row');row.append(el('span',t.ok?'toolcheck':'fail',t.ok?'✓':'!'),el('code','',t.name),el('span','',t.summary),el('small','',t.latency_ms+' ms'));node.append(row);node.querySelector('summary').textContent='Tool activity · '+(node.children.length-1)}
function updateChoices(cart){
  document.querySelectorAll('.dish-choice').forEach(b=>{
    const valid=!!activeSelection&&b.dataset.selection===activeSelection.id&&cart?.version===activeSelection.version;
    const selected=valid&&b.dataset.dish===activeSelection.draft_id;
    b.closest('.dish').classList.toggle('chosen',selected);
    b.textContent=selected?'✓ Selected':valid&&activeSelection.draft_id?'Choose instead':'Select dish';
    b.disabled=!valid||selected||busy||cartEditing;
    b.setAttribute('aria-pressed',String(selected));
  });
}
function cards(items,node,selection){
  if(!items?.length)return;
  const grid=el('div','dish-grid');
  for(const d of items){
    const card=el('div','dish'),qty=selection?.quantity||1;
    card.append(el('strong','',d.name),el('small','',d.restaurant_name),el('span','price',money(d.price*qty)), ...(qty>1?[el('small','',qty+' × '+money(d.price))]:[]),el('small','',d.eta_minutes+' min · ★ '+d.rating));
    const tags=el('div','tags');tags.append(el('span','tag',label(d.veg_type)),el('span','tag','Spice '+d.spice_level+'/5'));
    card.append(tags,el('small','',d.allergens.length?'Contains: '+d.allergens.map(label).join(', '):'No listed allergens'));
    if(selection){
      const b=el('button','dish-choice','Select dish');b.type='button';b.dataset.dish=d.id;b.dataset.selection=selection.id;b.disabled=true;
      b.setAttribute('aria-label','Select '+d.name+' from '+d.restaurant_name);
      b.onclick=()=>send('choose dish '+d.id+' '+selection.id,'Choose '+d.name+' from '+d.restaurant_name);
      card.append(b);
    }
    grid.append(card);
  }
  node.append(grid);
}
async function send(message,displayMessage=message){if(!message.trim()||busy||cartEditing||voiceBusy||!token)return;busy=true;$('voice').disabled=true;stopPlayback();$('reviewCart').disabled=true;document.querySelectorAll('.qty button,.dish-choice').forEach(b=>b.disabled=true);$('send').disabled=true;show('confirmActions',false);if(!/^(yes|confirm again|track\b)/i.test(message.trim()))invalidatePreview();$('messages').querySelector('.welcome')?.remove();$('messages').append(el('div','bubble userbubble',displayMessage));const agent=newAgent();let completed=false;scroll();try{await stream('/api/chat',{message},event=>{if(event.type==='status')agent.body.textContent=event.message;else if(event.type==='tool')traceRow(event,agent.trace);else if(event.type==='result'){completed=event.outcome!=='error';agent.body.textContent=event.reply;agent.trace.open=false;if(event.selection)activeSelection=event.selection;else if(!['Review cart','preview my cart','no'].includes(message))activeSelection=null;cards(event.cards,agent.content,event.selection);if(event.preview){invalidatePreview();const p=el('div','preview order-preview');p.append(el('h4','','Order preview · '+money(event.preview.total)),el('p','',(event.preview.items||[]).map(i=>i.quantity+' × '+i.name).join(' · ')),el('p','preview-status','ETA '+event.preview.eta_minutes+' min · No order placed'));agent.content.append(p)}renderCart(event.cart);if(['preview','extra_confirmation'].includes(event.outcome)){show('confirmActions',true);$('confirmSummary').textContent=event.outcome==='extra_confirmation'?'Extra approval · '+money(event.cart.total):'Review · '+money(event.cart.total);$('confirmYes').textContent=event.outcome==='extra_confirmation'?'Confirm again':'Confirm order'}if(event.order?.ok&&event.order.order_id){invalidatePreview();trackingMessage=el('p','preview','Tracking order…');trackingMessage.dataset.orderId=event.order.order_id;agent.content.append(trackingMessage);track(event.order.order_id,event.order)}if(event.meta)agent.content.append(el('small','muted',event.meta.model));if(event.voice_reply_id||window.speechSynthesis)addSpeakButton(event,agent.content);}scroll()})}catch(e){agent.body.textContent='Could not finish: '+e.message}finally{busy=false;$('send').disabled=false;$('voice').disabled=false;try{renderCart(await api('/api/cart'))}catch{}scroll();$('message').focus()}return completed}
$('chatForm').onsubmit=e=>{e.preventDefault();if(busy||cartEditing||voiceBusy)return;const text=$('message').value;$('message').value='';$('message').style.height='auto';send(text)};
$('message').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('chatForm').requestSubmit()}};
$('confirmYes').onclick=()=>send($('confirmYes').textContent==='Confirm again'?'confirm again':'yes');$('confirmNo').onclick=()=>send('no');
const prompts=[['₹','Something spicy under ₹300'],['✳','A light meal under ₹350'],['◷','Food arriving within 30 minutes'],['Ⅱ','A meal for two under ₹500']];
function welcome(){const w=el('div','welcome');w.append(el('span','hero-mark','✳'),el('h1','','What are you craving today?'),el('p','','Tell Genie your cravings, budget or dietary needs. I’ll handle the search.'));const grid=el('div','quick-grid');for(const [icon,p] of prompts){const b=el('button','quick');b.append(el('span','',icon),document.createTextNode(p));b.onclick=()=>send('Show me '+p.replace(/^./,c=>c.toLowerCase()));grid.append(b)}w.append(grid);const context=el('div','context-actions');for(const [label,message] of [['What’s good right now?','What should I eat right now?'],['My usual','Show me my usual']]){const b=el('button','context-prompt',label);b.type='button';b.onclick=()=>send(message);context.append(b)}w.append(context);$('messages').replaceChildren(w)}
welcome();$('newChat').onclick=async()=>{if(busy||cartEditing||voiceBusy||!token)return;closeDrawers();if(await send('start new chat')){activeSelection=null;welcome();invalidatePreview();}};
function closeDrawers(){
  $('sidebar').classList.remove('drawer-open');$('cartPanel').classList.remove('drawer-open');
  $('mobileMenu').setAttribute('aria-expanded','false');$('mobileCart').setAttribute('aria-expanded','false');show('drawerBackdrop',false);
}
function toggleDrawer(panel,button){const wasOpen=$(panel).classList.contains('drawer-open');closeDrawers();if(!wasOpen){$(panel).classList.add('drawer-open');$(button).setAttribute('aria-expanded','true');show('drawerBackdrop',true)}}
$('mobileMenu').onclick=()=>toggleDrawer('sidebar','mobileMenu');$('mobileCart').onclick=()=>toggleDrawer('cartPanel','mobileCart');$('drawerBackdrop').onclick=closeDrawers;$('closeCart').onclick=closeDrawers;
window.addEventListener('resize',()=>{if(innerWidth>950)closeDrawers();else if(innerWidth>700&&$('cartPanel').classList.contains('drawer-open'))closeDrawers()});
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeDrawers()});
$('message').addEventListener('input',()=>{$('message').style.height='auto';$('message').style.height=Math.min(150,$('message').scrollHeight)+'px'});
const orderSteps=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'];
const orderLabels={PLACED:'Order placed',ACCEPTED:'Restaurant accepted',PREPARING:'Preparing your meal',OUT_FOR_DELIVERY:'Out for delivery',DELIVERED:'Order delivered',CANCELLED:'Order cancelled'};
function timeline(o){
  if(!o?.ok||o.order_id!==activeOrder)return;
  trackingState=o;
  const idx=orderSteps.indexOf(o.status),cancelled=o.status==='CANCELLED',delivered=o.status==='DELIVERED';
  const status=orderLabels[o.status]||label(o.status);
  if(trackingMessage?.dataset.orderId===o.order_id)trackingMessage.textContent='Delivery status · '+label(o.status);
  $('tracking').dataset.state=o.status;
  $('trackStatus').textContent=status;
  $('trackMark').textContent=cancelled?'×':delivered?'✓':'◷';
  $('trackSummary').textContent=delivered||cancelled?'Simulated delivery · '+money(o.total):'Est. '+o.eta_minutes+' min at checkout · Simulation';
  $('trackDetails').firstChild.textContent=(delivered||cancelled?'View order ':'Track order ');
  $('trackId').textContent=o.order_id+' · '+status;
  const progress=$('trackProgress');progress.replaceChildren();
  progress.setAttribute('aria-label',cancelled?'Order cancelled':status+' · Step '+(idx+1)+' of 5');
  if(!cancelled)orderSteps.forEach((step,n)=>{const segment=el('span','track-segment'+(n<=idx?' complete':'')+(n===idx?' current':''));segment.title=orderLabels[step];progress.append(segment)});
  $('timeline').replaceChildren();
  if(cancelled)$('timeline').append(el('p','warning','Order cancelled'));
  else orderSteps.forEach((step,n)=>{
    const row=el('div','time-step'+(n<=idx?' done':'')+(n===idx?' current':''));
    if(n===idx)row.setAttribute('aria-current','step');
    row.append(el('span','step',n<=idx?'✓':String(n+1)),el('span','',orderLabels[step]));$('timeline').append(row);
  });
  const summary=$('trackOrderSummary');summary.replaceChildren();
  for(const item of o.items||[])summary.append(el('div','tracked-item',item.quantity+' × '+item.name+' · '+item.restaurant_name));
  summary.append(el('strong','',money(o.total)),el('small','muted','Original estimate: '+o.eta_minutes+' min'));
  $('trackNotice').textContent='Simulated delivery · The demo advances faster than the estimated delivery time.';
  $('cancelBtn').disabled=!['PLACED','ACCEPTED'].includes(o.status);
  show('tracking',true);
}
function trackingUnavailable(){
  $('trackSummary').textContent='Live updates paused · Refresh status';
  $('trackNotice').textContent='Live updates paused. The status shown is the last received update. Refresh to reconnect.';
  $('cancelBtn').disabled=true;
}
async function track(id,snapshot){
  trackingAbort?.abort();
  const controller=new AbortController();trackingAbort=controller;
  if(activeOrder!==id||!trackingState){
    trackingState=null;$('tracking').dataset.state='';
    $('trackStatus').textContent='Loading order…';$('trackSummary').textContent='Simulated delivery';
    $('trackId').textContent=id;$('trackProgress').replaceChildren();$('timeline').replaceChildren();$('trackOrderSummary').replaceChildren();
    $('trackMark').textContent='◷';$('trackDetails').firstChild.textContent='Track order ';$('trackNotice').textContent='Connecting to simulated delivery…';
    $('cancelBtn').disabled=true;
  }
  activeOrder=id;show('tracking',true);
  const hint=document.querySelector('.empty-hint');if(hint)hint.textContent='Track your order above the chat.';
  if(snapshot)timeline(snapshot);
  try{
    await stream('/api/orders/'+encodeURIComponent(id)+'/events',null,event=>{
      if(controller.signal.aborted)return;
      if(event.ok)timeline(event);else trackingUnavailable();
    },controller.signal);
    if(!controller.signal.aborted&&(!trackingState||!['DELIVERED','CANCELLED'].includes(trackingState.status)))trackingUnavailable();
  }catch(e){if(!controller.signal.aborted)trackingUnavailable()}
}
function openTracking(){closeDrawers();if(!$('trackingDialog').open)$('trackingDialog').showModal()}
$('trackDetails').onclick=openTracking;
$('closeTracking').onclick=()=>$('trackingDialog').close();
$('refreshTracking').onclick=()=>{if(activeOrder)track(activeOrder)};
$('cancelBtn').onclick=()=>{if(!busy&&!cartEditing&&!voiceBusy&&activeOrder){$('trackingDialog').close();send('cancel order '+activeOrder)}};
function modal(title){closeDrawers();$('modalTitle').textContent=title;$('modalBody').replaceChildren();$('modal').showModal();return $('modalBody')}
$('closeModal').onclick=()=>$('modal').close();
$('ordersBtn').onclick=async()=>{const b=modal('Order history');try{const orders=await api('/api/orders');if(!orders.length)b.append(el('p','muted','No orders yet.'));orders.forEach(o=>{const r=el('div','history-row'),left=el('div');left.append(el('strong','',o.order_id),el('div','muted',label(o.status)+' · '+money(o.total)));const bt=el('button','outline','Track');bt.onclick=()=>{$('modal').close();track(o.order_id,o);openTracking()};r.append(left,bt);b.append(r)})}catch(e){b.append(el('p','error',e.message))}};
$('mcpBtn').onclick=()=>{const b=modal('Connect your AI assistant');b.append(el('p','muted','Use a remote Streamable HTTP MCP client with this endpoint and Authorization header. Your token is private.'));const pre=el('pre','',location.origin+'/mcp');b.append(pre);const cp=el('button','outline','Copy bearer token');cp.onclick=async()=>{try{await navigator.clipboard.writeText(token);toast('Private token copied')}catch{toast('Clipboard unavailable')}};b.append(cp,el('p','muted','Set Authorization: Bearer YOUR_TOKEN in MCP Inspector or a compatible client. Token expires in 14 days.'))};
$('profileBtn').onclick=()=>{if(!profile){$('authScreen').scrollIntoView();return}const b=modal('Food profile'),form=el('form');const fields=$('prefs').cloneNode(true);fields.removeAttribute('id');fields.querySelector('#locationBtn').remove();fields.querySelector('#locationNote').remove();form.append(fields);const save=el('button','primary','Save preferences');save.type='submit';form.append(save);b.append(form);populate(form,profile);form.onsubmit=async e=>{e.preventDefault();try{const next=profileFrom(form);delete next.lat;delete next.lng;const changed=next.city!==profile.city||next.address!==profile.address;profile=await api('/api/profile','PUT',{...profile,...next,...(changed?{lat:null,lng:null}:{})});renderProfile();renderCart(await api('/api/cart'));invalidatePreview();$('modal').close();toast('Preferences updated. Review the cart before ordering.')}catch(e){toast(e.message)}}};
function setVoiceStatus(text,active=false){$('voiceStatus').textContent=text;$('voiceStatus').classList.toggle('recording',active)}
function insertTranscript(text){
  const input=$('message');input.value=(input.value?input.value.trim()+' ':'')+text.trim();
  input.dispatchEvent(new Event('input'));input.focus();
}
function stopMic(){
  clearTimeout(recordTimer);recordTimer=null;
  micStream?.getTracks().forEach(t=>t.stop());micStream=null;
}
function resetRecord(){
  stopMic();recorder=null;voiceBusy=false;$('voice').disabled=busy;$('voice').textContent='🎙';
  $('voice').setAttribute('aria-pressed','false');$('voice').setAttribute('aria-label','Record a voice request');
  $('send').disabled=busy||cartEditing;
}
function browserRecognition(){
  const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!Recognition)return toast('Voice input is not available in this browser. Type your request instead.');
  const r=new Recognition();r.lang='en-IN';r.interimResults=false;
  voiceBusy=true;$('voice').disabled=true;$('send').disabled=true;
  r.onresult=e=>{insertTranscript(e.results[0][0].transcript);setVoiceStatus('Transcript ready. Review it before sending.')};
  r.onerror=()=>setVoiceStatus('Browser recognition unavailable. You can type instead.');
  r.onend=()=>resetRecord();
  try{r.start();setVoiceStatus('Listening…',true)}catch{resetRecord();toast('Could not start voice input')}
}
async function recordVoice(){
  if(recorder?.state==='recording'){recorder.stop();return}
  if(busy||cartEditing||voiceBusy||!token)return;
  if(!voiceCfg.enabled){browserRecognition();return}
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){toast('Microphone recording is unavailable. Please type your request.');return}
  voiceBusy=true;$('voice').disabled=true;$('send').disabled=true;stopPlayback();
  setVoiceStatus('Waiting for microphone permission…');
  try{
    micStream=await navigator.mediaDevices.getUserMedia({audio:true});
    const formats=['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus'];
    const mime=formats.find(f=>MediaRecorder.isTypeSupported(f));
    recorder=mime?new MediaRecorder(micStream,{mimeType:mime}):new MediaRecorder(micStream);
    const active=recorder,chunks=[];
    active.ondataavailable=e=>{if(e.data?.size)chunks.push(e.data)};
    active.onerror=()=>{resetRecord();setVoiceStatus('Recording failed. Please try again or type.')};
    active.onstop=async()=>{
      stopMic();$('voice').disabled=true;setVoiceStatus('Transcribing with Sarvam…',true);
      const blob=new Blob(chunks,{type:active.mimeType||'audio/webm'});
      try{
        if(!blob.size||blob.size>voiceCfg.max_audio_bytes)throw Error('Recording is empty or too large.');
        const response=await fetch('/api/voice/transcribe',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':blob.type},body:blob});
        const data=await response.json();if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Transcription failed.');
        insertTranscript(data.transcript);setVoiceStatus('Sarvam transcript ready · Review numbers, allergens and quantities before sending.');
      }catch(e){setVoiceStatus(e.message+' Type your request instead.')}
      finally{resetRecord()}
    };
    active.start();$('voice').disabled=false;$('voice').textContent='■';$('voice').setAttribute('aria-pressed','true');$('voice').setAttribute('aria-label','Stop recording');
    setVoiceStatus('Recording… tap stop when finished (max '+voiceCfg.max_seconds+'s).',true);
    recordTimer=setTimeout(()=>{if(active.state==='recording')active.stop()},voiceCfg.max_seconds*1000);
  }catch(e){resetRecord();setVoiceStatus('Microphone permission unavailable. Please type instead.')}
}
$('voice').onclick=recordVoice;
function stopPlayback(){
  if(playing){playing.pause();playing.remove();playing=null}
  if(audioUrl){URL.revokeObjectURL(audioUrl);audioUrl=null}
  if(window.speechSynthesis)window.speechSynthesis.cancel();
  if(speakingButton){speakingButton.disabled=false;speakingButton.textContent='▶ Listen';speakingButton=null}
}
function addSpeakButton(event,container){
  if(!voiceCfg.enabled&&!window.speechSynthesis)return;
  const b=el('button','listen-reply','▶ Listen');b.type='button';b.setAttribute('aria-label','Read Genie reply aloud');
  b.onclick=async()=>{
    if(speakingButton===b){stopPlayback();return}
    stopPlayback();speakingButton=b;b.textContent='■ Stop';
    if(!voiceCfg.enabled){
      const u=new SpeechSynthesisUtterance(event.reply);u.lang='en-IN';u.onend=()=>{if(speakingButton===b)stopPlayback()};u.onerror=()=>{if(speakingButton===b)stopPlayback()};window.speechSynthesis.speak(u);return
    }
    try{
      const response=await fetch('/api/voice/synthesize',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify({reply_id:event.voice_reply_id})});
      if(!response.ok){const data=await response.json();throw Error(typeof data.detail==='string'?data.detail:'Spoken reply unavailable')}
      const audio=await response.blob();if(speakingButton!==b)return;
      audioUrl=URL.createObjectURL(audio);playing=new Audio(audioUrl);playing.controls=true;playing.className="reply-audio";container.append(playing);
      playing.onended=()=>{if(speakingButton===b)stopPlayback()};playing.onerror=()=>{if(speakingButton===b){stopPlayback();toast('Audio playback failed')}};
      try{await playing.play()}catch{toast("Tap play on the audio control to listen.")}
    }catch(e){if(speakingButton===b){stopPlayback();toast(e.message+'; the full reply is still visible.')}}
  };container.append(b)
}
window.addEventListener('pagehide',()=>{if(recorder){recorder.onstop=null;if(recorder.state==='recording')recorder.stop()}stopMic();stopPlayback()});

(async()=>{try{catalog=await api('/api/catalog');populate();$('health').textContent='System online';if(token){try{await enter()}catch{sessionStorage.removeItem('twiggy_token');token=null}}}catch(e){$('health').textContent='Unavailable';$('authError').textContent='Cannot connect to the commerce service.'}})();
