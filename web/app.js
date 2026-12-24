'use strict';
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e};
const show=(id,on)=>$(id).classList.toggle('hidden',!on);
const money=n=>'₹'+Number(n||0).toLocaleString('en-IN');
const label=s=>String(s||'').replaceAll('_',' ').replace(/\b\w/g,c=>c.toUpperCase());
let token=sessionStorage.getItem('twiggy_token'),profile=null,mode='demo',catalog=null,busy=false,cartEditing=false,activeOrder=null,trackingAbort=null,trackingMessage=null,activeSelection=null,coords={},toastTimer;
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
async function enter(){profile=await api('/api/profile');show('authScreen',false);show('workspace',true);show('logout',true);show('mobileMenu',true);show('mobileCart',true);renderProfile();renderCart(await api('/api/cart'));const orders=await api('/api/orders');const ongoing=orders.find(o=>!['DELIVERED','CANCELLED'].includes(o.status));if(ongoing)track(ongoing.order_id)}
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
  $('reviewCart').disabled=busy||cartEditing;updateChoices(c);
  if(!items.length){
    const empty=el('div','empty'),icon=el('div','bag-icon');
    icon.setAttribute('aria-hidden','true');
    const title=el('strong','','Your cart is empty');
    const hint=el('p','empty-hint',activeOrder?'Your latest order is in tracking below.':'Ask Genie for a meal to start your order.');
    const start=el('button','outline empty-action','Find a meal');
    start.type='button';start.onclick=()=>{closeDrawers();$('message').focus()};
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
  $('budgetWarning').replaceChildren();
  if(c.over_budget||c.high_value)$('budgetWarning').append(el('p','warning','Additional approval needed: '+(c.high_value?'high-value order':'above default budget')));
}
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
    const card=el('div','dish');
    card.append(el('strong','',d.name),el('small','',d.restaurant_name),el('span','price',money(d.price)),el('small','',d.eta_minutes+' min · ★ '+d.rating));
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
async function send(message,displayMessage=message){if(!message.trim()||busy||cartEditing||!token)return;busy=true;$('reviewCart').disabled=true;document.querySelectorAll('.qty button,.dish-choice').forEach(b=>b.disabled=true);$('send').disabled=true;show('confirmActions',false);$('messages').querySelector('.welcome')?.remove();$('messages').append(el('div','bubble userbubble',displayMessage));const agent=newAgent();scroll();try{await stream('/api/chat',{message},event=>{if(event.type==='status')agent.body.textContent=event.message;else if(event.type==='tool')traceRow(event,agent.trace);else if(event.type==='result'){agent.body.textContent=event.reply;if(event.selection)activeSelection=event.selection;else if(!['Review cart','preview my cart','no'].includes(message))activeSelection=null;cards(event.cards,agent.content,event.selection);if(event.preview){invalidatePreview();const p=el('div','preview order-preview');p.append(el('h4','','Order preview · '+money(event.preview.total)),el('p','',(event.preview.items||[]).map(i=>i.quantity+' × '+i.name).join(' · ')),el('p','preview-status','ETA '+event.preview.eta_minutes+' min · No order placed'));agent.content.append(p)}renderCart(event.cart);if(['preview','extra_confirmation'].includes(event.outcome)){show('confirmActions',true);$('confirmSummary').textContent=event.outcome==='extra_confirmation'?'Extra approval · '+money(event.cart.total):'Review · '+money(event.cart.total);$('confirmYes').textContent=event.outcome==='extra_confirmation'?'Confirm again':'Confirm order'}if(event.order?.ok&&event.order.order_id){invalidatePreview();trackingMessage=el('p','preview','Tracking order…');agent.content.append(trackingMessage);track(event.order.order_id)}if(event.meta)agent.content.append(el('small','muted',event.meta.model));}scroll()})}catch(e){agent.body.textContent='Could not finish: '+e.message}finally{busy=false;$('send').disabled=false;try{renderCart(await api('/api/cart'))}catch{}scroll();$('message').focus()}}
$('chatForm').onsubmit=e=>{e.preventDefault();const text=$('message').value;$('message').value='';$('message').style.height='auto';send(text)};
$('message').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('chatForm').requestSubmit()}};
$('confirmYes').onclick=()=>send($('confirmYes').textContent==='Confirm again'?'confirm again':'yes');$('confirmNo').onclick=()=>send('no');
const prompts=[['₹','Something spicy under ₹300'],['✳','A light meal under ₹350'],['◷','Food arriving within 30 minutes'],['Ⅱ','A meal for two under ₹500']];
function welcome(){const w=el('div','welcome');w.append(el('span','hero-mark','✳'),el('h1','','What are you craving today?'),el('p','','Tell Genie your cravings, budget or dietary needs. I’ll handle the search.'));const grid=el('div','quick-grid');for(const [icon,p] of prompts){const b=el('button','quick');b.append(el('span','',icon),document.createTextNode(p));b.onclick=()=>send('Show me '+p.replace(/^./,c=>c.toLowerCase()));grid.append(b)}w.append(grid);$('messages').replaceChildren(w)}
welcome();$('newChat').onclick=()=>{if(!busy&&!cartEditing){welcome();show('confirmActions',false);closeDrawers()}};
function closeDrawers(){
  $('sidebar').classList.remove('drawer-open');$('cartPanel').classList.remove('drawer-open');
  $('mobileMenu').setAttribute('aria-expanded','false');$('mobileCart').setAttribute('aria-expanded','false');show('drawerBackdrop',false);
}
function toggleDrawer(panel,button){const wasOpen=$(panel).classList.contains('drawer-open');closeDrawers();if(!wasOpen){$(panel).classList.add('drawer-open');$(button).setAttribute('aria-expanded','true');show('drawerBackdrop',true)}}
$('mobileMenu').onclick=()=>toggleDrawer('sidebar','mobileMenu');$('mobileCart').onclick=()=>toggleDrawer('cartPanel','mobileCart');$('drawerBackdrop').onclick=closeDrawers;$('closeCart').onclick=closeDrawers;
window.addEventListener('resize',()=>{if(innerWidth>950)closeDrawers();else if(innerWidth>700&&$('cartPanel').classList.contains('drawer-open'))closeDrawers()});
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeDrawers()});
$('message').addEventListener('input',()=>{$('message').style.height='auto';$('message').style.height=Math.min(150,$('message').scrollHeight)+'px'});
function timeline(o){if(!o.ok)return;if(trackingMessage)trackingMessage.textContent='Live delivery status · '+label(o.status);show('tracking',true);$('trackId').textContent=o.order_id+' · '+label(o.status);const steps=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'];let idx=steps.indexOf(o.status);$('timeline').replaceChildren();if(o.status==='CANCELLED')$('timeline').append(el('p','warning','Order cancelled'));else steps.forEach((s,n)=>{const row=el('div','time-step'+(n<=idx?' done':'')+(n===idx?' current':''));row.append(el('span','step',n<=idx?'✓':String(n+1)),el('span','',label(s)));$('timeline').append(row)});$('cancelBtn').disabled=!['PLACED','ACCEPTED'].includes(o.status)}
function track(id){trackingAbort?.abort();trackingAbort=new AbortController();activeOrder=id;const hint=document.querySelector('.empty-hint');if(hint)hint.textContent='Your latest order is in tracking below.';stream('/api/orders/'+id+'/events',null,timeline,trackingAbort.signal).catch(e=>{if(e.name!=='AbortError')toast(e.message)})}
$('cancelBtn').onclick=()=>send('cancel order '+activeOrder);
function modal(title){closeDrawers();$('modalTitle').textContent=title;$('modalBody').replaceChildren();$('modal').showModal();return $('modalBody')}
$('closeModal').onclick=()=>$('modal').close();
$('ordersBtn').onclick=async()=>{const b=modal('Order history');try{const orders=await api('/api/orders');if(!orders.length)b.append(el('p','muted','No orders yet.'));orders.forEach(o=>{const r=el('div','history-row'),left=el('div');left.append(el('strong','',o.order_id),el('div','muted',label(o.status)+' · '+money(o.total)));const bt=el('button','outline','Track');bt.onclick=()=>{$('modal').close();track(o.order_id)};r.append(left,bt);b.append(r)})}catch(e){b.append(el('p','error',e.message))}};
$('mcpBtn').onclick=()=>{const b=modal('Connect your AI assistant');b.append(el('p','muted','Use a remote Streamable HTTP MCP client with this endpoint and Authorization header. Your token is private.'));const pre=el('pre','',location.origin+'/mcp');b.append(pre);const cp=el('button','outline','Copy bearer token');cp.onclick=async()=>{try{await navigator.clipboard.writeText(token);toast('Private token copied')}catch{toast('Clipboard unavailable')}};b.append(cp,el('p','muted','Set Authorization: Bearer YOUR_TOKEN in MCP Inspector or a compatible client. Token expires in 14 days.'))};
$('profileBtn').onclick=()=>{if(!profile){$('authScreen').scrollIntoView();return}const b=modal('Food profile'),form=el('form');const fields=$('prefs').cloneNode(true);fields.removeAttribute('id');fields.querySelector('#locationBtn').remove();fields.querySelector('#locationNote').remove();form.append(fields);const save=el('button','primary','Save preferences');save.type='submit';form.append(save);b.append(form);populate(form,profile);form.onsubmit=async e=>{e.preventDefault();try{profile=await api('/api/profile','PUT',{...profile,...profileFrom(form)});renderProfile();renderCart(await api('/api/cart'));invalidatePreview();$('modal').close();toast('Preferences updated. Review the cart before ordering.')}catch(e){toast(e.message)}}};
$('voice').onclick=()=>{const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;if(!Recognition)return toast('Voice input not supported in this browser');const r=new Recognition();r.lang='en-IN';r.onresult=e=>{$('message').value=e.results[0][0].transcript;$('message').focus()};r.onerror=()=>toast('Voice input unavailable');r.start();toast('Listening…')};
(async()=>{try{catalog=await api('/api/catalog');populate();$('health').textContent='System online';if(token){try{await enter()}catch{sessionStorage.removeItem('twiggy_token');token=null}}}catch(e){$('health').textContent='Unavailable';$('authError').textContent='Cannot connect to the commerce service.'}})();
