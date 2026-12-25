// Lightweight DOM contract tests for the tracking renderer. Run: node --test tests/tracking_ui.test.js
// The browser smoke test covers the actual layout and interaction.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
function harness(){
  function element(tag='',cls='',text=''){
    return {tag,className:cls,textContent:text,children:[],dataset:{},attrs:{},firstChild:{textContent:''},
      append(...nodes){this.children.push(...nodes)},replaceChildren(...nodes){this.children=nodes},
      setAttribute(k,v){this.attrs[k]=v},showModal(){this.open=true},close(){this.open=false}};
  }
  const nodes=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],element()]));
  let emit;const hint=element();
  const ctx=vm.createContext({$:id=>{assert.ok(nodes[id],id);return nodes[id]},el:element,show:(id,on)=>nodes[id].visible=on,
    label:s=>s.replaceAll('_',' '),money:n=>'₹'+n,AbortController,encodeURIComponent,
    document:{querySelector:()=>hint},stream:(_path,_body,onEvent,signal)=>new Promise(resolve=>{emit=onEvent;signal.addEventListener('abort',resolve)}),
    activeOrder:null,trackingState:null,trackingAbort:null,trackingMessage:null,busy:false,cartEditing:false,voiceBusy:false,
    closeDrawers(){},send(){}});
  vm.runInContext(source.slice(source.indexOf('const orderSteps='),source.indexOf('function modal(title)')),ctx);
  return {ctx,nodes,hint,emit:(o)=>emit(o)};
}
const order=(status,id='O1')=>({ok:true,order_id:id,status,total:250,eta_minutes:30,items:[{quantity:2,name:'Idli',restaurant_name:'Cafe'}]});
test('status, timeline, summary, terminal state, and order isolation',()=>{
  const {ctx,nodes,hint,emit}=harness();
  ctx.trackingMessage={dataset:{orderId:'O1'}};
  ctx.track('O1',order('PLACED'));
  assert.equal(nodes.tracking.visible,true);
  assert.match(hint.textContent,/above the chat/);
  assert.equal(nodes.trackProgress.children.length,5);
  assert.equal(nodes.cancelBtn.disabled,false);
  assert.equal(nodes.timeline.children[0].attrs['aria-current'],'step');
  assert.match(nodes.trackOrderSummary.children[0].textContent,/2 × Idli/);
  emit(order('PREPARING'));
  assert.equal(nodes.trackStatus.textContent,'Preparing your meal');
  assert.equal(nodes.cancelBtn.disabled,true);
  emit(order('DELIVERED','O2'));
  assert.equal(nodes.trackStatus.textContent,'Preparing your meal');
  emit(order('DELIVERED'));
  assert.equal(nodes.trackStatus.textContent,'Order delivered');
  assert.equal(nodes.trackProgress.children.filter(c=>c.className.includes('complete')).length,5);
  assert.equal(ctx.trackingMessage.textContent,'Delivery status · DELIVERED');
  ctx.track('O2',order('CANCELLED','O2'));
  assert.equal(nodes.trackStatus.textContent,'Order cancelled');
  assert.equal(nodes.trackProgress.children.length,0);
  assert.equal(ctx.trackingMessage.textContent,'Delivery status · DELIVERED');
  nodes.trackDetails.onclick();assert.equal(nodes.trackingDialog.open,true);
  nodes.closeTracking.onclick();assert.equal(nodes.trackingDialog.open,false);
  ctx.trackingUnavailable();assert.match(nodes.trackSummary.textContent,/paused/);
  assert.equal(nodes.cancelBtn.disabled,true);
});
test('tracking strip is outside the cart and transcript and before messages',()=>{
  assert.ok(html.indexOf('id="tracking"')<html.indexOf('id="messages"'));
  assert.ok(html.indexOf('id="tracking"')>html.indexOf('class="chat-area"'));
  assert.equal((html.match(/id="tracking"/g)||[]).length,1);
});
