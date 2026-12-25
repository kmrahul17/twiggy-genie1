"use strict";
const $ = id => document.getElementById(id);
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
let scenarios = [], current = new Map(), cards = new Map(), running = false, report = null;
async function request(url, options) {
  const response = await fetch(url, {...options, cache:"no-store"});
  if (!response.ok) throw new Error("Request failed ("+response.status+")");
  return response.json();
}
function drawScenarios() {
  $("scenarioGrid").replaceChildren();
  for (const scenario of scenarios) {
    const card = node("article",undefined,"scenario"), header=node("div",undefined,"scenario-head");
    const badge=node("span","Not run","lab-state");
    header.append(node("h3",scenario.title),badge);
    const button = node("button","Run test","outline");
    button.type="button"; button.addEventListener("click",()=>run(scenario.id));
    const evidence = node("div");
    card.append(header,node("p",scenario.attack),node("div","Expected: "+scenario.expected,"expected"),button,evidence);
    $("scenarioGrid").append(card);
    cards.set(scenario.id,{badge,button,evidence});
  }
}
function applyResult(result) {
  current.set(result.id,result);
  const card=cards.get(result.id);
  card.badge.textContent=result.passed?"Passed":"Failed";
  card.badge.className="lab-state "+(result.passed?"pass":"fail");
  const details=node("details"), summary=node("summary",result.checks.filter(x=>x.passed).length+"/"+result.checks.length+" assertions · "+result.latency_ms.toFixed(1)+" ms");
  const checks=node("ul",undefined,"check-list");
  for (const check of result.checks) checks.append(node("li",(check.passed?"✓ ":"✕ ")+check.label,check.passed?"check-pass":"check-fail"));
  const trace=node("div",undefined,"trace-list");
  for (const step of result.trace) {
    const entry=node("div",undefined,"trace-event");
    entry.append(node("strong",step.step),node("code",JSON.stringify(step.observed,null,1)));
    trace.append(entry);
  }
  details.append(summary,checks,node("h4","Observed backend responses"),trace);
  if (!result.passed) details.open=true;
  card.evidence.replaceChildren(details);
}
function updateSummary() {
  const values=[...current.values()], passed=values.filter(x=>x.passed).length;
  $("liveSummary").textContent=values.length?passed+"/"+values.length+" executed scenarios passed · "+(scenarios.length-values.length)+" not run":"Ready to test · "+scenarios.length+" adversarial scenarios";
  $("liveSummary").className="live-summary "+(values.length?(passed===values.length?"success":"failure"):"");
}
async function run(key) {
  if (running) return;
  running=true;
  $("runAll").disabled=true;
  for (const [id,card] of cards) {
    card.button.disabled=true;
    if (key==="all"||id===key) {
      current.delete(id);card.evidence.replaceChildren();
      card.badge.className="lab-state running";card.badge.textContent="Running…";
    }
  }
  $("liveSummary").className="live-summary";
  $("liveSummary").textContent="Executing isolated backend checks…";
  try {
    const data=await request("/api/lab/run",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({scenario:key})});
    data.results.forEach(applyResult);
    updateSummary();
  } catch (error) {
    $("liveSummary").textContent="Could not execute tests: "+error.message+". Please retry.";
    $("liveSummary").className="live-summary failure";
    for (const [id,card] of cards) if (key==="all"||id===key) {card.badge.className="lab-state";card.badge.textContent="Not run";}
  } finally {
    running=false;$("runAll").disabled=false;
    for (const card of cards.values()) card.button.disabled=false;
  }
}
function metric(label,value,detail,progress) {
  const el=node("div",undefined,"lab-metric");
  el.append(node("span",label),node("strong",String(value)),node("small",detail));
  if (typeof progress==="number") {
    const bar=node("div",undefined,"lab-progress"), fill=node("i");
    fill.style.width=Math.max(0,Math.min(100,progress))+"%";bar.append(fill);el.append(bar);
  }
  $("metrics").append(el);
}
function drawReport(reports) {
  report=reports.strict;
  if (!report) { $("metrics").append(node("p","No recorded strict report is bundled."));return; }
  metric("Strict task success",report.task_success_rate+"%",report.successes+"/"+report.cases+" cases",report.task_success_rate);
  metric("Constraint violations",report.constraint_violations,"Across recorded cases");
  metric("Avg. tool calls",report.average_tool_calls,"Calls per intent");
  metric("Avg. latency",report.average_latency_ms+" ms","Local environment");
  metric("Estimated LLM cost","$"+report.cost_usd,"Recorded benchmark");
  if(reports.recovery) {
    const r=reports.recovery;
    $("recovery").append(node("strong",r.successes+"/"+r.cases+" separate recovery cases passed. "),document.createTextNode(r.exact_catalog_blocked+" exact requests lacked catalog matches. Recovery uses explicit user-approved alternatives or revised constraints."));
  }
  if (reports.unseen && reports.unseen_baseline) {
    const after=reports.unseen,before=reports.unseen_baseline,box=$("unseenRegression");
    const comparable=after.results.filter(x=>before.results.some(y=>y.name===x.name));
    const matchedPassed=comparable.filter(x=>x.passed).length;
    box.append(node("strong","Original regression: "+before.passed+"/"+before.cases+" before → "+matchedPassed+"/"+comparable.length+" after. Expanded suite: "+after.passed+"/"+after.cases+". "),document.createTextNode("Separate recorded local test suite; not a hidden-test score. "));
    const details=node("details"), list=node("ul",undefined,"check-list");
    details.append(node("summary","Inspect the actual before/after cases"));
    for (const result of after.results) {
      const old=before.results.find(x=>x.name===result.name), li=node("li");
      li.append(node("strong",result.name+" — "+(old?(old.passed?"pass":"fail"):"new case")+" → "+(result.passed?"pass":"fail")),node("p",result.messages.join(" → ")));
      const checks=node("ul",undefined,"check-list");
      for (const [k,v] of Object.entries(result.checks)) checks.append(node("li",(v?"✓ ":"✕ ")+k,v?"check-pass":"check-fail"));
      li.append(checks);list.append(li);
    }
    details.append(list);box.append(details);
  }
  drawRows();
}
function drawRows() {
  $("evalRows").replaceChildren();
  if (!report) return;
  const filter=$("evalFilter").value;
  for (const result of report.results) {
    if ((filter==="pass"&&!result.success)||(filter==="fail"&&result.success)) continue;
    const tr=node("tr"), intent=node("td",result.intent), details=node("details",undefined,"eval-detail");
    details.append(node("summary","See assertions and reply"),node("p",result.reply||""));
    const checks=node("ul",undefined,"check-list");
    for (const [key,value] of Object.entries(result.checks||{})) checks.append(node("li",(value?"✓ ":"✕ ")+key.replaceAll("_"," "),value?"check-pass":"check-fail"));
    details.append(checks);intent.append(details);
    const outcome=node("td");outcome.append(node("span",result.success?"Passed":"Unmet","lab-state "+(result.success?"pass":"fail")),node("div",result.outcome,"lab-note"));
    tr.append(node("td","#"+result.id),intent,outcome,node("td",result.latency_ms.toFixed(1)+" ms"));$("evalRows").append(tr);
  }
}
$("runAll").addEventListener("click",()=>run("all"));
$("evalFilter").addEventListener("change",drawRows);
request("/api/lab").then(data=>{
  scenarios=data.scenarios;drawScenarios();updateSummary();drawReport(data.reports);$("runAll").disabled=false;
}).catch(error=>$("liveSummary").textContent="Unable to load Safety Lab: "+error.message);
