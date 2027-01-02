"""Interactive single-file dashboard (HTML + Plotly.js).

The page embeds the pipeline results as JSON and renders everything client side, so it works
from a file, GitHub Pages or any static host. The plan selector re-computes KPIs and charts
in the browser from the embedded monthly aggregates.
"""
from __future__ import annotations

import json

PLOTLY_CDN = "https://cdn.plot.ly/plotly-2.35.2.min.js"


def render(results: dict) -> str:
    payload = json.dumps(results, default=str).replace("</", "<\\/")
    return TEMPLATE.replace("__PLOTLY__", PLOTLY_CDN).replace("__DATA__", payload)


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ClaimsIQ | Healthcare claims analytics (synthetic data)</title>
<script src="__PLOTLY__"></script>
<style>
:root{--ink:#14213d;--muted:#5c6b82;--line:#e3e8f0;--bg:#f5f7fb;--card:#fff;--teal:#0f9d8a;--blue:#2f5bea;--red:#d6455d;--amber:#e8a317;--violet:#7a4fd6}
*{box-sizing:border-box}body{margin:0;font-family:Inter,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;background:var(--bg);color:var(--ink)}
header{background:linear-gradient(120deg,#0b1d3a,#18386b 60%,#0f6f78);color:#fff;padding:22px 32px 0}
.top{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:12px}
h1{margin:0;font-size:24px;letter-spacing:.2px}h1 span{color:#6fe3cf}
.sub{opacity:.8;font-size:13px;margin-top:4px}
.badge{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.25);border-radius:999px;padding:4px 12px;font-size:12px}
.controls{display:flex;gap:10px;align-items:center;font-size:13px}
select{padding:6px 10px;border-radius:8px;border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;font-size:13px}
select option{color:#14213d}
nav{display:flex;gap:4px;margin-top:18px;flex-wrap:wrap}
nav button{background:transparent;border:0;color:#cfe0ff;padding:10px 16px;font-size:14px;cursor:pointer;border-radius:10px 10px 0 0;font-weight:500}
nav button.active{background:var(--bg);color:var(--ink);font-weight:700}
main{padding:22px 32px 40px;max-width:1380px;margin:0 auto}
section{display:none}section.active{display:block}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:18px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.kpi .l{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.6px}
.kpi .v{font-size:26px;font-weight:700;margin-top:4px}.kpi .d{font-size:12px;margin-top:2px;color:var(--muted)}
.up{color:var(--red)}.down{color:var(--teal)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(480px,1fr));gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.card h3{margin:0 0 2px;font-size:15px}.card p.n{margin:0 0 6px;color:var(--muted);font-size:12.5px;line-height:1.4}
.chart{height:330px}.chart.tall{height:390px}
#t_flag{overflow-x:auto}#t_flag table{min-width:650px}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:right}
th:first-child,td:first-child{text-align:left}th{color:var(--muted);font-weight:600;font-size:12px;cursor:default}
.rec{display:grid;grid-template-columns:44px 1fr auto;gap:14px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:12px}
.rec .rk{width:36px;height:36px;border-radius:50%;background:var(--ink);color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700}
.rec h4{margin:0 0 4px;font-size:16px}.rec .f{font-size:13.5px;line-height:1.45}.rec .m{font-size:12px;color:var(--muted);margin-top:6px;line-height:1.5}
.rec .imp{text-align:right;min-width:140px}.rec .imp b{font-size:22px;color:var(--teal);display:block}.rec .imp span{font-size:11px;color:var(--muted)}
.tag{display:inline-block;font-size:11px;padding:2px 8px;border-radius:999px;background:#eef2fb;color:var(--blue);margin-right:6px}
.gate{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--line);font-size:13px}
.ok{color:var(--teal);font-weight:700}.bad{color:var(--red);font-weight:700}
.foot{color:var(--muted);font-size:12px;margin-top:26px;line-height:1.5}
</style></head><body>
<header>
  <div class="top">
    <div><h1>Claims<span>IQ</span></h1>
      <div class="sub">End-to-end claims analytics: ingestion, data quality, ETL, models and recommendations</div></div>
    <div class="controls"><span class="badge">Synthetic data, no PHI</span>
      <label>Plan <select id="plan"><option>All plans</option></select></label></div>
  </div>
  <nav id="nav"></nav>
</header>
<main>
<section id="overview" class="active"><div class="kpis" id="kpis"></div>
  <div class="grid"><div class="card"><h3>Cost per member per month</h3><p class="n" id="pmpmnote"></p><div id="c_pmpm" class="chart"></div></div>
  <div class="card"><h3>Where the money goes</h3><p class="n">Paid dollars by service category for the selected plan.</p><div id="c_cat" class="chart"></div></div></div></section>
<section id="cost"><div class="grid">
  <div class="card"><h3>Paid by category over time</h3><p class="n">Monthly paid dollars, stacked by service category.</p><div id="c_stack" class="chart tall"></div></div>
  <div class="card"><h3>Utilization per 1,000 members (annualized)</h3><p class="n">Emergency visits and inpatient admissions per 1,000 members, as a descriptive trend. It does not show whether any visit was avoidable.</p><div id="c_util" class="chart tall"></div></div>
  <div class="card"><h3>Plan comparison</h3><p class="n">Latest-12-month PMPM by plan and the share of billed dollars that end up paid.</p><div id="c_plans" class="chart"></div></div>
  <div class="card"><h3>PMPM forecast</h3><p class="n" id="fcnote"></p><div id="c_fc" class="chart"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Plan comparison allowing for age and chronic conditions</h3><p class="n" id="ra_note"></p><div id="t_ra" style="overflow-x:auto"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Forecast holdout by service month</h3>
  <p class="n">All plans. Actual and predicted dollars per member per month (PMPM). The model is fit before the holdout starts. The seasonal baseline uses the same month a year earlier.</p><div id="t_fc_holdout"></div></div></div></section>
<section id="denials"><div class="grid">
  <div class="card"><h3>Denied billed dollars by reason</h3><p class="n">Denied billed dollars by stated reason. Billed amounts are charges, not collectible dollars.</p><div id="c_reason" class="chart"></div></div>
  <div class="card"><h3>Denial rate by month</h3><p class="n">Share of decided claims denied. Pending claims are left out.</p><div id="c_drate" class="chart"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>How long do claims take?</h3><p class="n" id="tat_note"></p><div id="t_tat"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>When should a filing alert fire?</h3><p class="n" id="filing_note"></p><div id="t_filing"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Where is prior authorization missing?</h3><p class="n">Selected plan. Claims that required prior authorization, by service category, with the denial rate when none was recorded and when it was. The synthetic generator makes missing authorization a cause of denial, so the gap is by construction. Intervals are 95% Wilson. Billed amounts are charges, not recoverable dollars.</p><div id="t_auth"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Highest denial-risk claims in the test window</h3><p class="n">Scored by the denial model on months it never saw in training. Rank uses the full score, with exact ties ordered by claim ID. Displayed probabilities are rounded. "Denial outcome" is the observed denied/not-denied label. The worklist uses all plans. "Model-sensitive inputs" lists the inputs that, changed one at a time to a training reference (median for numeric inputs, most common for categorical inputs), lower this claim's predicted risk the most. Each line shows the input value, reference and change in predicted probability. These substitutions describe model behavior, not causes or recommended changes, and need not describe a valid claim.</p><div id="t_work"></div></div></div></section>
<section id="providers"><div class="grid">
  <div class="card" style="grid-column:1/-1"><h3>Provider billing and denial profile</h3><p class="n">Each dot is a provider with at least 40 claims. Outliers are flagged where billed-to-allowed sits two or more standard deviations above specialty peers. A screen for review, not a finding of fault.</p><div id="c_prov" class="chart tall"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Top outliers</h3><div id="t_prov"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Denial rate clearly above specialty peers</h3><p class="n" id="screen_note"></p><div id="t_screen"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Out-of-network use by service category</h3><p class="n">Selected plan. Share of claims and allowed dollars out of network, with mean allowed per claim and denial rate on each side. The synthetic generator prices out-of-network units higher and makes that status a cause of denial, so those gaps are by construction. Mean allowed is not adjusted for procedure mix.</p><div id="t_oon"></div></div></div></section>
<section id="members"><div class="kpis" id="hckpis"></div><div class="grid">
  <div class="card"><h3>High-cost member capture curve</h3><p class="n" id="capnote"></p><div id="c_cap" class="chart"></div></div>
  <div class="card"><h3>Outreach list (top predicted risk)</h3><p class="n">Held-out members, ranked by predicted probability of landing in the top 5% of spend in the next six months.</p><div id="t_out"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>How large should the outreach list be?</h3><p class="n" id="cap_note"></p><div id="t_cap"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Risk tiers: model score against what happened</h3><p class="n" id="tier_note"></p><div id="t_tier"></div></div></div></section>
<section id="models"><div class="grid">
  <div class="card"><h3>Denial model calibration</h3><p class="n" id="calnote"></p><div id="c_cal" class="chart"></div></div>
  <div class="card"><h3>Which features the denial model relies on</h3><p class="n">Drop in AUC when each feature is shuffled on held-out claims. Describes the model, not the cause of denials.</p><div id="c_imp" class="chart"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Model vs simple rules</h3><div id="t_model"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>How certain are the headline numbers?</h3><p class="n" id="ci_note"></p><div id="t_ci"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Denial model errors by plan and age band (diagnostic)</h3><p class="n" id="sub_note"></p><div id="t_sub"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Who a fixed review budget would flag (diagnostic)</h3><p class="n" id="flag_note"></p><div id="t_flag"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Input drift, held-out months vs training months</h3><p class="n" id="drift_note"></p><div id="t_drift"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Input drift by held-out service month</h3><p class="n">Each month uses the same training reference. Smaller cohorts can make PSI more sensitive to a few values. These are descriptive checks on synthetic inputs, not tests of model performance.</p><div id="t_drift_month"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Model error by held-out service month</h3><p class="n" id="perf_note"></p><div id="t_perf"></div></div></div></section>
<section id="quality"><div class="kpis" id="dqkpis"></div><div class="grid">
  <div class="card"><h3>Rows rejected by rule</h3><p class="n">Defects injected into the raw extract on purpose; the pipeline must find every one.</p><div id="c_dq" class="chart"></div></div>
  <div class="card"><h3>Quality gates</h3><p class="n" id="mart_note"></p><div id="gates"></div></div>
  <div class="card" style="grid-column:1/-1"><h3>Data contracts on the raw files (checked before the ETL)</h3><p class="n" id="contract_note"></p><div id="contracts"></div></div></div></section>
<section id="recs"><div id="reclist"></div></section>
<div class="foot" id="foot"></div>
</main>
<script>
const D = __DATA__;
const C = {teal:'#0f9d8a',blue:'#2f5bea',red:'#d6455d',amber:'#e8a317',violet:'#7a4fd6',slate:'#8896ab',navy:'#14213d'};
const PLANS = [...new Set(D.monthly.map(r=>r.plan))].sort();
const CATS = [...new Set(D.category.map(r=>r.category))].sort();
const PAL = [C.blue,C.teal,C.amber,C.red,C.violet,'#3aa6d9','#9bb11f','#e0704a','#4c5d7a','#b36fc4'];
const money = v => '$'+Math.round(v).toLocaleString();
const moneyK = v => Math.abs(v)>=1e6 ? '$'+(v/1e6).toFixed(2)+'M' : Math.abs(v)>=1e3 ? '$'+(v/1e3).toFixed(0)+'K' : '$'+Math.round(v);
const pct = (v,d=1) => (v*100).toFixed(d)+'%';
const L = (extra={}) => Object.assign({margin:{l:56,r:16,t:8,b:72},paper_bgcolor:'#fff',plot_bgcolor:'#fff',font:{family:'Inter,Segoe UI,Arial',size:12,color:C.navy},legend:{orientation:'h',y:-0.32},xaxis:{gridcolor:'#eef1f6'},yaxis:{gridcolor:'#eef1f6'}},extra);
const CFG = {displayModeBar:false,responsive:true};
const sel = document.getElementById('plan');
PLANS.forEach(p=>{const o=document.createElement('option');o.textContent=p;sel.appendChild(o)});
{const q=new URLSearchParams(location.search).get('plan'); if(q && PLANS.includes(q)) sel.value=q;}   // deep link: ?plan=HMO
const inPlan = r => sel.value==='All plans' || r.plan===sel.value;
const sum = (a,k) => a.reduce((s,r)=>s+r[k],0);
const months = [...new Set(D.monthly.map(r=>r.month))].sort();

const TABS = [['overview','Overview'],['cost','Cost & trend'],['denials','Denials'],['providers','Providers'],['members','Members & risk'],['models','Models'],['quality','Data quality'],['recs','Recommendations']];
const nav = document.getElementById('nav');
TABS.forEach(([id,label],i)=>{const b=document.createElement('button');b.textContent=label;b.dataset.id=id;if(i===0)b.className='active';b.onclick=()=>show(id);nav.appendChild(b)});
function show(id){document.querySelectorAll('section').forEach(s=>s.classList.toggle('active',s.id===id));document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.id===id));window.scrollTo(0,0);setTimeout(()=>window.dispatchEvent(new Event('resize')),30);history.replaceState(null,'','#tab-'+id)}

function monthly(plan){ // aggregate rows across selected plans per month
  return months.map(m=>{const rows=D.monthly.filter(r=>r.month===m && (plan==='All plans'||r.plan===plan));
    const mm=sum(rows,'member_months');return {month:m,mm,paid:sum(rows,'paid'),claims:sum(rows,'claims'),denied:sum(rows,'denied_claims'),decided:sum(rows,'decided_claims'),
      deniedBilled:sum(rows,'denied_billed'),billed:sum(rows,'billed'),ed:sum(rows,'ed_visits'),admits:sum(rows,'admits'),pmpm:mm?sum(rows,'paid')/mm:0}})}

function renderKpis(){
  const M=monthly(sel.value), last=M[M.length-1];
  const r6=M.slice(-6), p6=M.slice(-18,-12);
  const cur6=sum(r6,'paid')/sum(r6,'mm'), pri6=p6.length===6?sum(p6,'paid')/sum(p6,'mm'):null;
  const yoy=pri6?(cur6/pri6-1):null;
  const l12=M.slice(-12), mm12=sum(l12,'mm');
  const k=[['Paid (window)',moneyK(sum(M,'paid')),M.length+' months of claims'],
    ['PMPM, last 6 months','$'+cur6.toFixed(0),yoy===null?'':`<span class="${yoy>0?'up':'down'}">${yoy>0?'+':''}${(yoy*100).toFixed(1)}%</span> vs same 6 months a year earlier`],
    ['Denial rate',pct(sum(M,'denied')/sum(M,'decided')),moneyK(sum(M,'deniedBilled'))+' billed on denied claims'],
    ['ED visits / 1,000',(sum(l12,'ed')*12/mm12*1000).toFixed(0),'last 12 months, annualized'],
    ['Admits / 1,000',(sum(l12,'admits')*12/mm12*1000).toFixed(0),'last 12 months, annualized'],
    ['Claims',sum(M,'claims').toLocaleString(),sum(M,'mm').toLocaleString()+' member-months']];
  document.getElementById('kpis').innerHTML=k.map(x=>`<div class="kpi"><div class="l">${x[0]}</div><div class="v">${x[1]}</div><div class="d">${x[2]}</div></div>`).join('');
}

function renderOverview(){
  const traces=[];
  if(sel.value==='All plans'){PLANS.forEach((p,i)=>{const M=monthly(p);traces.push({x:M.map(r=>r.month),y:M.map(r=>r.pmpm),name:p,mode:'lines',line:{width:1.6,color:PAL[i+2],dash:'dot'}})})}
  const M=monthly(sel.value);
  traces.push({x:M.map(r=>r.month),y:M.map(r=>r.pmpm),name:sel.value,mode:'lines+markers',line:{width:3,color:C.blue},marker:{size:5}});
  Plotly.react('c_pmpm',traces,L({yaxis:{title:'Paid per member per month ($)',gridcolor:'#eef1f6'}}),CFG);
  document.getElementById('pmpmnote').textContent=sel.value==='All plans'?'Blended trend with each plan dotted. Winter peaks are built into the synthetic generator.':'Selected plan only.';
  const rows=D.category.filter(inPlan),byCat={};rows.forEach(r=>byCat[r.category]=(byCat[r.category]||0)+r.paid);
  const ents=Object.entries(byCat).sort((a,b)=>a[1]-b[1]);
  Plotly.react('c_cat',[{type:'bar',orientation:'h',x:ents.map(e=>e[1]),y:ents.map(e=>e[0]),marker:{color:C.teal},text:ents.map(e=>moneyK(e[1])),textposition:'outside',cliponaxis:false}],L({margin:{l:90,r:60,t:8,b:36},xaxis:{gridcolor:'#eef1f6',tickformat:'$,.0s'}}),CFG);
}

function renderCost(){
  const rows=D.category.filter(inPlan);
  const tr=CATS.map((c,i)=>{const by={};rows.filter(r=>r.category===c).forEach(r=>by[r.month]=(by[r.month]||0)+r.paid);return {type:'bar',name:c,x:months,y:months.map(m=>by[m]||0),marker:{color:PAL[i%PAL.length]}}});
  Plotly.react('c_stack',tr,L({barmode:'stack',yaxis:{tickformat:'$.2s',gridcolor:'#eef1f6'}}),CFG);
  const M=monthly(sel.value);
  Plotly.react('c_util',[{x:M.map(r=>r.month),y:M.map(r=>r.mm?r.ed*12000/r.mm:null),name:'ED visits / 1,000',mode:'lines+markers',line:{color:C.red,width:3}},
    {x:M.map(r=>r.month),y:M.map(r=>r.mm?r.admits*12000/r.mm:null),name:'Admits / 1,000',mode:'lines+markers',line:{color:C.violet,width:3}}],L(),CFG);
  const pl=PLANS.map(p=>{const R=monthly(p).slice(-12);return {p,pmpm:sum(R,'paid')/sum(R,'mm'),paidShare:sum(R,'paid')/sum(R,'billed')}});
  Plotly.react('c_plans',[{type:'bar',name:'PMPM ($)',x:pl.map(r=>r.p),y:pl.map(r=>r.pmpm),marker:{color:C.blue},text:pl.map(r=>'$'+r.pmpm.toFixed(0)),textposition:'outside'},
    {type:'scatter',mode:'lines+markers',name:'Paid / billed',x:pl.map(r=>r.p),y:pl.map(r=>r.paidShare),yaxis:'y2',line:{color:C.amber,width:3}}],
    L({margin:{l:56,r:56,t:16,b:72},yaxis:{title:'PMPM ($)',gridcolor:'#eef1f6',range:[0,Math.max(...pl.map(r=>r.pmpm))*1.15]},yaxis2:{overlaying:'y',side:'right',range:[0.1,0.36],tickformat:'.0%',showgrid:false,title:'Paid / billed'}}),CFG);
  const F=D.forecast,h=F.history,f=F.forecast;
  Plotly.react('c_fc',[{x:h.map(r=>r.month),y:h.map(r=>r.pmpm),name:'Actual (all plans)',mode:'lines+markers',line:{color:C.blue,width:3}},
    {x:f.map(r=>r.month).concat(f.map(r=>r.month).reverse()),y:f.map(r=>r.high).concat(f.map(r=>r.low).reverse()),fill:'toself',mode:'lines',fillcolor:'rgba(15,157,138,.18)',line:{width:0},name:'80% band',hoverinfo:'skip'},
    {x:[h[h.length-1].month].concat(f.map(r=>r.month)),y:[h[h.length-1].pmpm].concat(f.map(r=>r.pmpm)),name:'Forecast',mode:'lines+markers',line:{color:C.teal,width:3,dash:'dash'}}],L({yaxis:{gridcolor:'#eef1f6',title:'PMPM ($)'},
      xaxis:{range:[new Date(Date.parse(h[0].month+'-01')-15*864e5).toISOString().slice(0,10),f[f.length-1].month+'-20']}}),CFG);   // no axis tick past the data cut-off
  document.getElementById('fcnote').textContent=`${F.method}. Backtest on the last ${F.backtest_months} months: MAPE ${pct(F.backtest_mape)} versus ${F.backtest_mape_seasonal_naive==null?'n/a':pct(F.backtest_mape_seasonal_naive)} for a seasonal-naive baseline (same month last year); lower is better. ${F.rolling_origin_1m?`One month ahead across ${F.rolling_origin_1m.origins} rolling origins: model ${pct(F.rolling_origin_1m.mape_model)}, seasonal-naive ${pct(F.rolling_origin_1m.mape_seasonal_naive)}. Compare each method on the same window; there are ${h.length} months of history. The original residual-only 80% band held the next month in ${F.rolling_origin_1m.band_inside} of ${F.rolling_origin_1m.origins} of those origins (${pct(F.rolling_origin_1m.band_coverage)}, nominal ${pct(F.rolling_origin_1m.band_nominal)}). The drawn band uses the larger of that spread (${F.rolling_origin_1m.in_sample_sd}) and the one-month-ahead RMSE (${F.rolling_origin_1m.one_step_rmse}); it is calibrated on those same origins, so its coverage there (${F.rolling_origin_1m.widened_band_inside_same_origins} of ${F.rolling_origin_1m.origins}) is not a fresh test, and a handful of overlapping origins is a small check.`:''} Trend about $${F.trend_per_month}/month. Forecast ignores the plan selector.`;
  const pmpmDollars=v=>v==null?'n/a':v.toLocaleString('en-US',{style:'currency',currency:'USD'});
  const RA=D.risk_adjusted_plans;
  document.getElementById('ra_note').textContent=`All plans side by side, ${RA.months} service months to ${RA.last_month}; the selected plan is bold. Expected is what a plan's mix of age band and chronic-condition count (0, 1, 2, 3 or more) would cost at the all-plan rate for each group. Observed over expected above 1.00 is higher than that. Allowed amounts are used because paid also moves with cost sharing. 95% intervals come from ${RA.replicates.toLocaleString()} resamples of members; an interval that includes 1.00 cannot be told apart from what the mix predicts. The synthetic generator sends some plans out of network more often and prices those claims higher, so such gaps are by construction. Nothing else is adjusted for, and recent months are incomplete at the ${D.data_cutoff} data cut-off. Not a ranking of plan quality.`;
  document.getElementById('t_ra').innerHTML='<table><tr><th>Plan</th><th>Members</th><th>Mean age</th><th>Mean conditions</th><th>Paid PMPM</th><th>Allowed PMPM</th><th>Expected allowed PMPM</th><th>Observed / expected (95% interval)</th><th>Adjusted allowed PMPM</th></tr>'+RA.rows.map(r=>`<tr${r.plan===sel.value?' style="font-weight:700"':''}><td>${r.plan}</td><td>${r.members.toLocaleString()}</td><td>${r.mean_age.toFixed(1)}</td><td>${r.mean_conditions.toFixed(2)}</td><td>${pmpmDollars(r.paid_pmpm)}</td><td>${pmpmDollars(r.allowed_pmpm)}</td><td>${pmpmDollars(r.expected_allowed_pmpm)}</td><td>${r.observed_to_expected==null?'n/a':`${r.observed_to_expected.toFixed(2)} (${r.low.toFixed(2)} to ${r.high.toFixed(2)})`}</td><td>${r.adjusted_allowed_pmpm==null?'n/a':pmpmDollars(r.adjusted_allowed_pmpm)}</td></tr>`).join('')+'</table>';
  document.getElementById('t_fc_holdout').innerHTML='<table><thead><tr><th scope="col">Service month</th><th scope="col">Actual PMPM</th><th scope="col">Model PMPM</th><th scope="col">Seasonal baseline PMPM</th></tr></thead><tbody>'+F.backtest.map(r=>`<tr><td>${r.month}</td><td>${pmpmDollars(r.actual)}</td><td>${pmpmDollars(r.model)}</td><td>${pmpmDollars(r.seasonal_naive)}</td></tr>`).join('')+'</tbody></table>';
}

function renderDenials(){
  const rows=D.denial_reasons.filter(inPlan),by={};rows.forEach(r=>by[r.denial_reason]=(by[r.denial_reason]||0)+r.billed);
  const e=Object.entries(by).sort((a,b)=>a[1]-b[1]);
  Plotly.react('c_reason',[{type:'bar',orientation:'h',x:e.map(x=>x[1]),y:e.map(x=>x[0]),marker:{color:C.red},text:e.map(x=>moneyK(x[1])),textposition:'outside',cliponaxis:false}],L({margin:{l:180,r:60,t:8,b:36},xaxis:{tickformat:'$,.0s',gridcolor:'#eef1f6'}}),CFG);
  const M=monthly(sel.value);
  Plotly.react('c_drate',[{x:M.map(r=>r.month),y:M.map(r=>r.decided?r.denied/r.decided:null),mode:'lines+markers',line:{color:C.red,width:3},name:'Denial rate'}],L({yaxis:{tickformat:'.1%',gridcolor:'#eef1f6'}}),CFG);
  const FA=D.filing_alerts;
  document.getElementById('filing_note').textContent=`Data cut-off ${D.data_cutoff}: services not submitted by then are missing, so late claims for recent months are undercounted. Selected plan. For each alert day, claims still unsubmitted that many days after service, and how many later passed the ${FA.limit_days}-day limit used in this synthetic data. An earlier alert makes a longer queue for the same late claims. Looks back over submitted claims only, so encounters never submitted are missing and the late share is likely understated. It does not show that an alert would get a claim filed. Timely-filing denials with a recorded lag of ${FA.limit_days} days or less, not counted in the last column: ${(FA.rows.find(r=>r.plan===sel.value)||{}).denials_at_or_under_limit} (the generator flags lateness before rounding to whole days).`;
  document.getElementById('t_filing').innerHTML=`<table><tr><th>Alert day</th><th>Still unsubmitted</th><th>Per service month (average)</th><th>Later past ${FA.limit_days} days</th><th>Share of queue that went late</th><th>Denied for timely filing</th></tr>`+
    FA.rows.filter(r=>r.plan===sel.value).map(r=>`<tr><td>Day ${r.alert_day}</td><td>${r.open_claims.toLocaleString()}</td><td>${r.open_per_service_month==null?'n/a':r.open_per_service_month.toLocaleString()}</td><td>${r.late_claims.toLocaleString()}</td><td>${r.late_share==null?'n/a':pct(r.late_share)}</td><td>${r.timely_filing_denials.toLocaleString()}</td></tr>`).join('')+'</table>';
  const paRate=(p,ci)=>p==null?'n/a':`${pct(p)} (${pct(ci[0])} to ${pct(ci[1])})`;
  document.getElementById('t_auth').innerHTML='<table><tr><th>Category</th><th>Required it</th><th>None recorded</th><th>Share missing</th><th>Denied when missing</th><th>Denied when obtained</th><th>Billed on denied, missing</th></tr>'+D.prior_auth.filter(r=>r.plan===sel.value).map(r=>`<tr><td>${r.category}</td><td>${r.required.toLocaleString()}</td><td>${r.missing.toLocaleString()}</td><td>${pct(r.missing_share)}</td><td>${paRate(r.denial_rate_missing,r.interval_missing)}</td><td>${paRate(r.denial_rate_obtained,r.interval_obtained)}</td><td>${money(r.denied_billed_missing)}</td></tr>`).join('')+'</table>';
  const w=D.denial_worklist;
  const reasonValue=v=>v==null?'missing':String(typeof v==='number'?Number(v.toPrecision(4)):v).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
  document.getElementById('t_work').innerHTML='<table><tr><th>Rank</th><th>Claim</th><th>Provider</th><th>Procedure</th><th>Category</th><th>Plan</th><th>Billed</th><th>Risk</th><th style="text-align:left">Model-sensitive inputs</th><th>Denial outcome</th></tr>'+
    w.map(r=>`<tr><td>${r.rank}</td><td>${r.claim_id}</td><td>${r.provider_id}</td><td>${r.procedure_code}</td><td>${r.category}</td><td>${r.plan}</td><td>${money(r.billed_amount)}</td><td>${pct(r.p_denial,2)}</td><td style="text-align:left">${(r.reasons||[]).map(x=>`${x.feature}: ${reasonValue(x.input_value)} to ${reasonValue(x.training_reference)} (-${x.risk_drop_pp.toFixed(1)} pp)`).join('<br>')||'no drop of at least 0.5 pp'}</td><td class="${r.is_denied?'bad':'ok'}">${r.is_denied?'denied':'not denied'}</td></tr>`).join('')+'</table>';
}

function renderProviders(){
  const P=D.providers.filter(r=>r.billed_to_allowed!=null);
  const specs=[...new Set(P.map(r=>r.specialty))].sort();
  const tr=specs.map((s,i)=>{const R=P.filter(r=>r.specialty===s);return {type:'scatter',mode:'markers',name:s,x:R.map(r=>r.billed_to_allowed),y:R.map(r=>r.denial_rate),
    text:R.map(r=>`${r.provider_id}<br>${r.claims} claims<br>z=${r.billed_ratio_z==null?'n/a':r.billed_ratio_z.toFixed(1)}`),hoverinfo:'text',
    marker:{size:R.map(r=>6+Math.sqrt(r.claims)/2.2),color:PAL[i%PAL.length],opacity:.75,line:{width:R.map(r=>r.billed_ratio_z>=2?2:0),color:C.navy}}}});
  Plotly.react('c_prov',tr,L({xaxis:{title:'Billed-to-allowed ratio',gridcolor:'#eef1f6'},yaxis:{title:'Denial rate',tickformat:'.0%',gridcolor:'#eef1f6'}}),CFG);
  const out=P.filter(r=>r.billed_ratio_z>=2).sort((a,b)=>b.billed_ratio_z-a.billed_ratio_z).slice(0,10);
  const PS=D.provider_screen;
  const opt=(v,f)=>v==null?'n/a':f(v);
  const TA=D.turnaround;
  document.getElementById('tat_note').textContent=`Selected plan, decided claims by service category. Days from service to submission and from submission to decision. Data cut-off ${D.data_cutoff}: ${(TA.pending[sel.value]||0).toLocaleString()} claims were still pending then and are not timed, so recent decision times lean short. The synthetic generator sets decision time without regard to plan or category, so gaps between rows are chance. The last service date is ${TA.last_service_date} and the latest decision date is ${TA.last_decision_date}. Not a regulatory timeliness measure.`;
  document.getElementById('t_tat').innerHTML='<table><tr><th>Category</th><th>Claims</th><th>Median days to submit</th><th>Median days to decide</th><th>90th percentile to decide</th><th>Decided after 30 days</th></tr>'+TA.rows.filter(r=>r.plan===sel.value).map(r=>`<tr><td>${r.category}</td><td>${r.claims.toLocaleString()}</td><td>${r.median_submit_days}</td><td>${r.median_decision_days}</td><td>${r.p90_decision_days.toFixed(0)}</td><td>${pct(r.over_30_share)}</td></tr>`).join('')+'</table>';
  document.getElementById('t_oon').innerHTML='<table><tr><th>Category</th><th>Claims</th><th>Out of network</th><th>Share of claims</th><th>Share of allowed</th><th>Mean allowed, out</th><th>Mean allowed, in</th><th>Denial rate, out</th><th>Denial rate, in</th></tr>'+D.out_of_network.filter(r=>r.plan===sel.value).map(r=>`<tr><td>${r.category}</td><td>${r.claims.toLocaleString()}</td><td>${r.oon_claims.toLocaleString()}</td><td>${pct(r.oon_claim_share)}</td><td>${opt(r.oon_allowed_share,pct)}</td><td>${opt(r.oon_mean_allowed,money)}</td><td>${opt(r.in_mean_allowed,money)}</td><td>${opt(r.oon_denial_rate,pct)}</td><td>${opt(r.in_denial_rate,pct)}</td></tr>`).join('')+'</table>';
  document.getElementById('screen_note').textContent=`All plans. ${PS.flagged.length} of ${PS.providers_screened} providers with at least ${PS.min_claims} claims have a 95% interval entirely above the denial rate of the other providers in their specialty. Each interval is tested separately, so some can be chance: even if every provider matched its peers, about ${Math.round(0.025*PS.providers_screened)} of ${PS.providers_screened} would be expected to show up. ${PS.surviving} of the ${PS.flagged.length} also pass a stricter check that allows for testing ${PS.providers_screened} providers at once (Benjamini-Hochberg, 5% false discovery rate, exact binomial against the peer rate). Start with those. Claims are treated as independent and the peer rate as fixed. Out-of-network providers are expected to deny more in this synthetic data. A list to review, not a finding about a provider.`;
  document.getElementById('t_screen').innerHTML=PS.flagged.length?'<table><tr><th>Provider</th><th>Specialty</th><th>Network</th><th>Denied / claims</th><th>Denial rate (95% interval)</th><th>Specialty peers</th><th>Passes multiple-testing check</th><th>Most common reason</th></tr>'+
    PS.flagged.map(r=>`<tr><td>${r.provider_id}</td><td>${r.specialty}</td><td>${r.in_network?'in':'out'}</td><td>${r.denials.toLocaleString()} / ${r.claims.toLocaleString()}</td><td>${pct(r.rate)} (${pct(r.low)} to ${pct(r.high)})</td><td>${pct(r.peer_rate)}</td><td>${r.survives_adjustment?'yes':'no'}</td><td>${r.top_reason} (${r.top_reason_claims})</td></tr>`).join('')+'</table>':'<p class="n">No provider meets the screen.</p>';
  document.getElementById('t_prov').innerHTML='<table><tr><th>Provider</th><th>Specialty</th><th>Claims</th><th>Billed / allowed</th><th>Z vs peers</th><th>Denial rate</th><th>High-severity code share</th></tr>'+
    out.map(r=>`<tr><td>${r.provider_id}</td><td>${r.specialty}</td><td>${r.claims}</td><td>${r.billed_to_allowed.toFixed(2)}x</td><td>${r.billed_ratio_z.toFixed(1)}</td><td>${pct(r.denial_rate)}</td><td>${r.high_severity_share==null?'n/a':pct(r.high_severity_share,0)}</td></tr>`).join('')+'</table>';
}

function renderMembers(){
  const m=D.high_cost_model;
  document.getElementById('hckpis').innerHTML=[['AUC',m.auc.toFixed(2),'prior-spend ranking: '+m.auc_baseline_prior_spend.toFixed(2)],['Top-decile lift',m.lift_top_decile.toFixed(1)+'x','prior-spend ranking: '+m.lift_top_decile_baseline.toFixed(1)+'x'],
    ['Spend in top decile',pct(m.spend_share_top_decile,0),'prior-spend ranking: '+pct(m.spend_share_top_decile_baseline,0)],['Members scored',m.members_scored.toLocaleString(),'held out, never trained on']]
    .map(x=>`<div class="kpi"><div class="l">${x[0]}</div><div class="v">${x[1]}</div><div class="d">${x[2]}</div></div>`).join('');
  const c=m.capture_curve;
  Plotly.react('c_cap',[{x:[0].concat(c.map(r=>r.pct_members)),y:[0].concat(c.map(r=>r.capture)),name:'Model',mode:'lines',line:{color:C.blue,width:3},fill:'tozeroy',fillcolor:'rgba(47,91,234,.1)'},
    {x:[0,1],y:[0,1],name:'Random',mode:'lines',line:{color:C.slate,dash:'dash'}}],L({xaxis:{title:'Share of members contacted (highest risk first)',tickformat:'.0%',gridcolor:'#eef1f6'},yaxis:{title:'Share of high-cost members found',tickformat:'.0%',gridcolor:'#eef1f6'}}),CFG);
  document.getElementById('capnote').textContent=`Label: top ${pct(m.top_share,0)} of members by paid dollars over the final ${m.label_months} months (paid above $${Math.round(m.threshold_paid_label_window).toLocaleString()}). Features come from the earlier ${m.feature_months} months only.`;
  document.getElementById('t_out').innerHTML='<table><tr><th>Member</th><th>Plan</th><th>Age</th><th>Prior paid</th><th>ED</th><th>Admits</th><th>Risk</th><th>Later paid (observed)</th><th>Was high-cost</th></tr>'+
    D.outreach.map(r=>`<tr><td>${r.member_id}</td><td>${r.plan}</td><td>${r.age}</td><td>${money(r.f_paid)}</td><td>${r.f_ed}</td><td>${r.f_admit}</td><td>${pct(r.risk,0)}</td><td>${money(r.l_paid)}</td><td>${r.high_cost?'yes':'no'}</td></tr>`).join('')+'</table>';
  document.getElementById('tier_note').textContent='Held-out members grouped by model risk rank. Compare the mean model score with the observed high-cost share: a gap means the score should be read as a ranking, not as a probability. Intervals are 95% Wilson and rest on one split. Paid is the label window total per member. A tier does not show that outreach would change anything. Synthetic data.';
  document.getElementById('t_tier').innerHTML='<table><tr><th>Tier</th><th>Members</th><th>Mean model score</th><th>Observed high-cost</th><th>95% interval</th><th>Score vs interval</th><th>Mean paid per member</th><th>Share of paid</th></tr>'+m.tiers.map(r=>`<tr><td>${r.tier}</td><td>${r.members}</td><td>${pct(r.mean_score)}</td><td>${pct(r.observed_rate)} (${r.high_cost})</td><td>${pct(r.observed_ci[0])} to ${pct(r.observed_ci[1])}</td><td>${r.score_vs_observed}</td><td>${money(r.mean_paid)}</td><td>${pct(r.paid_share)}</td></tr>`).join('')+'</table>';
  document.getElementById('cap_note').textContent=`Held-out members only (${m.members_scored.toLocaleString()}). "Found" means a listed member who was in the high-cost group over the label window. Compared with ranking by prior paid per month. Small lists rest on few members, there are no intervals here, and finding a member does not show that outreach would change their cost. Synthetic data.`;
  document.getElementById('t_cap').innerHTML='<table><tr><th>List size</th><th>Members listed</th><th>Model: found</th><th>Model: share of list</th><th>Model: share of all high-cost</th><th>Prior spend: found</th><th>Prior spend: share of list</th><th>Prior spend: share of all high-cost</th></tr>'+m.capacity.map(r=>`<tr><td>top ${pct(r.share,0)}</td><td>${r.members}</td><td>${r.model_hits}</td><td>${pct(r.model_precision)}</td><td>${pct(r.model_capture)} (${r.model_hits} of ${r.high_cost_members})</td><td>${r.baseline_hits}</td><td>${pct(r.baseline_precision)}</td><td>${pct(r.baseline_capture)}</td></tr>`).join('')+'</table>';
}

function renderModels(){
  const m=D.denial_model,cal=m.calibration;
  Plotly.react('c_cal',[{x:cal.map(r=>r.predicted),y:cal.map(r=>r.actual),mode:'lines+markers',name:'Deciles',line:{color:C.blue,width:3},text:cal.map(r=>'decile '+r.decile),hoverinfo:'text+x+y'},
    {x:[0,0.4],y:[0,0.4],mode:'lines',name:'Perfect',line:{color:C.slate,dash:'dash'}}],L({xaxis:{title:'Predicted denial probability',tickformat:'.0%',gridcolor:'#eef1f6'},yaxis:{title:'Actual denial rate',tickformat:'.0%',gridcolor:'#eef1f6'}}),CFG);
  document.getElementById('calnote').textContent=`Trained on service months before ${m.test_from}; tested on ${m.test_rows.toLocaleString()} later claims. Points near the diagonal mean the probabilities can be trusted as probabilities.`;
  const imp=[...m.importance].reverse();
  Plotly.react('c_imp',[{type:'bar',orientation:'h',x:imp.map(r=>r.auc_drop),y:imp.map(r=>r.feature),marker:{color:C.violet}}],L({margin:{l:170,r:20,t:8,b:36},xaxis:{title:'AUC drop when shuffled',gridcolor:'#eef1f6'}}),CFG);
  const a=m.model,b=m.rule_baseline;
  document.getElementById('t_model').innerHTML=`<table><tr><th>Metric</th><th>Gradient boosting model</th><th>Three-rule baseline</th></tr>
  <tr><td>ROC AUC</td><td>${a.auc.toFixed(3)}</td><td>${b.auc.toFixed(3)}</td></tr>
  <tr><td>Average precision (base rate ${pct(m.base_rate)})</td><td>${a.avg_precision.toFixed(3)}</td><td>${b.avg_precision.toFixed(3)}</td></tr>
  <tr><td>Precision in the riskiest 5% of claims</td><td>${pct(a.precision_top5pct)}</td><td>n/a</td></tr>
  <tr><td>Denied dollars found in the riskiest 10%</td><td>${pct(a.denied_dollars_captured_top10pct,0)}</td><td>n/a</td></tr>
  <tr><td>Brier score (lower is better)</td><td>${a.brier.toFixed(4)}</td><td>n/a</td></tr>
  <tr><td>Rule baseline: flags ${pct(b.flag_rate,0)} of claims, precision</td><td>n/a</td><td>${pct(b.precision)}</td></tr></table>
  <p class="n" style="margin-top:10px">Baseline: flag a claim if prior authorization is missing, the provider is out of network, or submission took over 90 days.</p>`;
  const V=D.validation,hc=V.high_cost,f2=x=>x==null?'n/a':x.toFixed(3),ci=a=>a&&a[0]!=null?`[${a[0].toFixed(3)}, ${a[1].toFixed(3)}]`:'n/a';
  const row=(n,o)=>`<tr><td>${n}</td><td>${o.model.toFixed(3)} ${ci(o.model_ci)}</td><td>${o.baseline.toFixed(3)} ${ci(o.baseline_ci)}</td><td>${(o.diff>=0?'+':'')+o.diff.toFixed(3)} ${ci(o.diff_ci)}</td><td>${pct(o.share_resamples_model_better,0)}</td></tr>`;
  document.getElementById('ci_note').textContent=`${V.interval}, ${V.n_boot} resamples of the held-out set, evaluated on the same rows for model and baseline. If the difference interval includes zero, this test set cannot separate them.`;
  document.getElementById('t_ci').innerHTML=`<table><tr><th>High-cost member model</th><th>Model</th><th>Prior-spend ranking</th><th>Difference</th><th>Resamples where model wins</th></tr>${row('ROC AUC',hc.auc)}${row('Top-decile lift (x)',hc.top_decile_lift)}</table>
  <p class="n" style="margin-top:10px">Denial model ROC AUC ${V.denial_auc.model.toFixed(3)} ${ci(V.denial_auc.model_ci)}. The denial model is clearly better than chance; the high-cost model is not distinguishable from ranking by prior spend on this sample.</p>`;
  document.getElementById('sub_note').textContent=V.notes[1]+' '+V.notes[0]+' AUC needs both denied and non-denied claims. The outcome counts show how much data supports each row.';
  const unavailable={low_volume:'low volume',no_denials:'no denials',no_non_denials:'no non-denials'};
  const sg=(t,rows)=>`<tr><th colspan="6" style="background:#f4f6fb">${t}</th></tr>`+rows.map(r=>`<tr><td>${r.group}</td><td>${r.claims.toLocaleString()}</td><td>${pct(r.actual_rate)} (${r.denials.toLocaleString()} / ${r.claims.toLocaleString()})</td><td>${pct(r.mean_predicted)}</td><td>${(r.calibration_gap_pp>=0?'+':'')+r.calibration_gap_pp.toFixed(2)} pp</td><td>${r.auc==null?'n/a ('+unavailable[r.auc_status]+')':r.auc.toFixed(3)}</td></tr>`).join('');
  document.getElementById('t_sub').innerHTML=`<table><tr><th>Group</th><th>Held-out claims</th><th>Actual denial rate (denied / total)</th><th>Mean predicted</th><th>Calibration gap</th><th>AUC</th></tr>${sg('Plan',V.subgroups.plan)}${sg('Age band',V.subgroups.age_band)}</table>`;
  const RF=V.review_flags,fr=(t,o)=>`<tr><th colspan="7" style="background:#f4f6fb">${t}</th></tr>`+o.groups.map(r=>`<tr><td>${r.group}${r.low_volume?' (low volume)':''}</td><td>${r.claims.toLocaleString()}</td><td>${r.flagged.toLocaleString()}</td><td>${pct(r.flag_rate)}</td><td>${r.flag_rate_ratio.toFixed(2)}x</td><td>${r.precision==null?'n/a':pct(r.precision)+(r.precision_ci?' ['+pct(r.precision_ci[0])+', '+pct(r.precision_ci[1])+']':'')}</td><td>${r.denial_capture_rate==null?'n/a':pct(r.denial_capture_rate)+' ('+r.flagged_denials.toLocaleString()+' / '+r.denials.toLocaleString()+')'}</td></tr>`).join('');
  const ties=RF.plan.cutoff_ties_excluded?` ${RF.plan.cutoff_ties_excluded.toLocaleString()} additional claims tied at the cutoff and were left out by input row order to keep the budget fixed.`:'';
  const range=RF.plan.cutoff_denials_range;
  const rangeNote=range?` Changing only which tied claims filled those slots could have captured ${range[0].toLocaleString()} to ${range[1].toLocaleString()} denials in this holdout. These bounds use observed outcomes, not a rule for picking claims or a forecast.`:'';
  document.getElementById('flag_note').textContent=`Hypothetical review scenario: flag the top ${pct(RF.plan.review_frac,0)} of held-out claims by denial score (${RF.plan.flagged.toLocaleString()} slots; last selected score about ${RF.plan.threshold}).${ties} The selected claims include ${RF.plan.flagged_denials.toLocaleString()} of ${RF.plan.denials.toLocaleString()} actual denials.${rangeNote} Precision asks how many flags were denials. Denials captured asks how many actual denials were flagged. Precision and capture are not shown for groups marked low volume. Precision intervals treat claims as independent and can be too narrow if claims cluster. A ratio of 1.00x means the group is flagged at the overall rate. This is not a test of fairness.`;
  document.getElementById('t_flag').innerHTML=`<table><tr><th>Group</th><th>Held-out claims</th><th>Flagged</th><th>Flag rate</th><th>Ratio to overall</th><th>Precision of flags (95% interval)</th><th>Denials captured (flagged / actual)</th></tr>${fr('Plan',RF.plan)}${fr('Age band',RF.age_band)}</table>`;
  const pm=D.denial_model;
  document.getElementById('perf_note').textContent=`Brier score is average squared error, lower is better. The reference column guesses the training denial rate (${pct(pm.training_denial_rate)}) for every claim. Skill above 0 means the model beat that guess that month. These are point values without intervals, on synthetic data; four months are not a trend. Data cut-off ${D.data_cutoff}: claims filed more than 90 days late mostly cannot have arrived yet for the latest months, so those months show fewer late-filing denials than they will end up with.`;
  document.getElementById('t_perf').innerHTML=`<table><tr><th>Service month</th><th>Claims</th><th>Actual denial rate</th><th>Mean predicted</th><th>AUC</th><th>Brier, model</th><th>Brier, training rate</th><th>Skill</th></tr>${pm.performance_by_month.map(r=>`<tr><td>${r.month}</td><td>${r.claims.toLocaleString()}</td><td>${pct(r.actual_rate)} (${r.denials.toLocaleString()})</td><td>${pct(r.mean_predicted)}</td><td>${r.auc==null?'n/a':r.auc.toFixed(3)}</td><td>${r.brier.toFixed(4)}</td><td>${r.brier_train_rate.toFixed(4)}</td><td>${r.brier_skill==null?'n/a':pct(r.brier_skill)}</td></tr>`).join('')}</table>`;
  const dr=D.denial_model.drift;
  document.getElementById('drift_note').textContent=`${dr.training_claims.toLocaleString()} training claims and ${dr.held_out_claims.toLocaleString()} held-out claims. ${dr.note}`;
  const missing=v=>v==null?'n/a':pct(v,2);
  const months=dr.by_service_month;
  const monthMaps=months.map(m=>new Map(m.rows.map(r=>[r.feature,r])));
  const cell=r=>r?.psi==null?'<td>n/a</td>':`<td class="${r.status==='stable'?'ok':'bad'}">${r.psi.toFixed(3)} (${r.status})</td>`;
  document.getElementById('t_drift_month').innerHTML=months.length?`<table><tr><th>Input</th>${months.map(m=>`<th>${m.month}<br>${m.claims.toLocaleString()} claims</th>`).join('')}</tr>${dr.rows.map(r=>`<tr><td>${r.feature}</td>${monthMaps.map(m=>cell(m.get(r.feature))).join('')}</tr>`).join('')}</table>`:'No held-out service months.';

  document.getElementById('t_drift').innerHTML='<table><tr><th>Input</th><th>Type</th><th>Training missing</th><th>Held-out missing</th><th>Outside training (held out)</th><th>PSI</th><th>Status (rule of thumb)</th></tr>'+dr.rows.map(r=>`<tr><td>${r.feature}</td><td>${r.kind}</td><td>${missing(r.train_missing_share)}</td><td>${missing(r.held_out_missing_share)}</td><td>${r.held_out_outside_training==null?'n/a':pct(r.held_out_outside_training_share,2)+' ('+r.held_out_outside_training.toLocaleString()+' / '+r.held_out_present.toLocaleString()+')'}</td><td>${r.psi==null?'n/a':r.psi.toFixed(3)}</td><td class="${r.status==='stable'?'ok':'bad'}">${r.status}</td></tr>`).join('')+'</table>';
}

function renderQuality(){
  const q=D.quality;
  document.getElementById('dqkpis').innerHTML=[['Raw rows',q.raw_rows.toLocaleString(),'as received'],['Clean rows',q.clean_rows.toLocaleString(),'in fact_claim'],['Rejected',q.rejected_rows.toLocaleString(),pct(q.reject_rate,2)+' of raw'],['Gates',q.gates.filter(g=>g.passed).length+' / '+q.gates.length,q.all_passed?'all passed':'FAILURES']]
    .map(x=>`<div class="kpi"><div class="l">${x[0]}</div><div class="v">${x[1]}</div><div class="d">${x[2]}</div></div>`).join('');
  const r=[...q.rules].reverse();
  Plotly.react('c_dq',[{type:'bar',orientation:'h',x:r.map(x=>x.rows),y:r.map(x=>x.rule),marker:{color:C.amber},text:r.map(x=>x.rows),textposition:'outside',cliponaxis:false,hovertext:r.map(x=>x.description),hoverinfo:'text'}],L({margin:{l:170,r:64,t:8,b:36},xaxis:{range:[0,Math.max(...r.map(x=>x.rows))*1.18],gridcolor:'#eef1f6'}}),CFG);
  const ct=D.contracts;
  document.getElementById('contract_note').textContent=ct.note+' Dimension tables allow no bad rows; the claims feed allows a small share because corrupted rows are rejected and counted by the ETL.';
  document.getElementById('contracts').innerHTML=ct.tables.map(t=>`<div class="gate"><span>${t.table}: ${t.rows.toLocaleString()} rows, ${t.bad_rows} breaching a column rule (${pct(t.bad_row_rate,2)}; allowed ${pct(t.allowed_bad_row_rate,2)})</span><span class="${t.passed?'ok':'bad'}">${t.passed?'PASS':'FAIL'}</span></div>`).join('');
  document.getElementById('mart_note').textContent=`All plans: ${q.monthly_mart_mismatches.toLocaleString()} plan-month mismatches. The monthly mart checks member-months, claims, denials, and billed, allowed and paid totals against enrollment and clean claims.`;
  document.getElementById('gates').innerHTML=q.gates.map(g=>`<div class="gate"><span>${g.gate}</span><span class="${g.passed?'ok':'bad'}">${g.passed?'PASS':'FAIL'}</span></div>`).join('');
}

function renderRecs(){
  document.getElementById('reclist').innerHTML='<div class="card" style="margin-bottom:12px;font-size:13px;color:#445566"><b>How to read this tab.</b> These are planning scenarios for human review on synthetic data, not forecasts or directives. Dollar values are hypothetical and rest on the stated assumptions. Denied billed amounts are charges, not collectible savings, so they are converted to allowed-amount terms first. Nothing here restricts clinical care.</div>'+D.recommendations.map(r=>`<div class="rec"><div class="rk">${r.rank}</div>
   <div><h4>${r.title}</h4><div class="f">${r.finding}</div><div class="m"><span class="tag">${r.owner}</span><span class="tag">Effort: ${r.effort}</span><b>Action:</b> ${r.action}<br><b>Assumption:</b> ${r.assumption}<br>${r.caveat?`<b>Caveat:</b> ${r.caveat}<br>`:''}<b>Evidence:</b> ${r.evidence}</div></div>
   <div class="imp"><b>${r.annual_impact_usd?moneyK(r.annual_impact_usd):'n/a'}</b><span>${r.annual_impact_usd?'hypothetical scenario value per year, only if the assumption holds':'enabler, no separate value'}</span></div></div>`).join('');
}

function renderAll(){renderKpis();renderOverview();renderCost();renderDenials()}
sel.onchange=renderAll;
renderAll();renderProviders();renderMembers();renderModels();renderQuality();renderRecs();
document.getElementById('foot').innerHTML=`All data is synthetic and contains no PHI. Data cut-off ${D.data_cutoff}: ${D.kpis.claims.toLocaleString()} clean claims across ${D.kpis.months} service months, ${D.quality.pending_claims.toLocaleString()} of them still pending. Pending claims count as claims and billed, not as paid or denied, so recent months are incomplete. Dollar estimates are planning scenarios under the stated assumptions, not forecasts. Model metrics describe this synthetic generator, not real-world performance.`;
if(location.hash.startsWith('#tab-')){const id=location.hash.slice(5);if(TABS.some(t=>t[0]===id))show(id)}
</script></body></html>
"""
