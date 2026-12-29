// Снимки настоящего приложения для слайдов: node presentation/shots.mjs
import {writeFileSync, mkdirSync} from "node:fs"; import {join} from "node:path"; import {chrome, workspace, sleep, HERE} from "./chrome.mjs";
const out = join(HERE, "shots"); mkdirSync(out, {recursive: true}); const w = await workspace(), c = await chrome({width: 1440, height: 900, scale: 1.75});
const page = async (hash, wait = 1100) => { await c.run(`sessionStorage.removeItem("trail"); location.hash = ${JSON.stringify(hash)}`); await sleep(wait); await c.until("!document.querySelector('.wait')"); };
const save = async (name, clip) => writeFileSync(join(out, name), await c.shot({format: "jpeg", quality: 90, ...clip ? {clip: {...clip, scale: 1}} : {}}));
const box = q => c.run(`(()=>{const b=document.querySelector(${JSON.stringify(q)}).getBoundingClientRect();return {x:b.x+scrollX,y:b.y+scrollY,width:b.width,height:b.height}})()`);
await c.go(w.base + "/"); await sleep(3200); await save("overview.jpg");

const o = await c.run("fetch('/api/overview').then(r=>r.json()).then(o=>({story:o.stories[0], stories:o.stories.length, levels:o.levels, network:o.network.roles, flow:o.flow, state:o.state, turnover:o.turnover}))"); writeFileSync(join(out, "facts.json"), JSON.stringify(o, null, 1));
await page("#/t/T000380"); await save("transaction.jpg"); await page("#/a/ACC0144"); await save("account.jpg"); await page("#/net/ACC0144"); await save("near.jpg"); await save("near-graph.jpg", await box(".net")); await page("#/net"); await save("network.jpg"); await save("network-graph.jpg", await box("#net"));
await page("#/r/" + await c.run("fetch('/api/flows').then(r=>r.json()).then(f=>f.rows[0].id)")); await save("flow.jpg"); await page("#/s/" + o.story.story_id); await save("story.jpg"); writeFileSync(join(out, "story.svg.html"), await c.run(`Promise.all([import("/train.js"), fetch("/api/transactions").then(r=>r.json())]).then(([m,t])=>String(m.train(t.rows.filter(r=>${JSON.stringify(o.story.transaction_ids)}.includes(r.id)),{width:640,step:84})))`));
await c.run("document.querySelector('#open').click()"); await c.until("location.hash.startsWith('#/c/') && document.querySelector('.next')"); await sleep(900); await save("case.jpg");
await page("#/a/ACC0144"); await c.run("traceHelper.open().then(()=>traceHelper.ask('Есть ли обычное объяснение?'))"); await c.until("document.querySelector('#talk .lines')"); await sleep(500); await save("helper.jpg"); await save("helper-panel.jpg", await box("#helper"));
await c.close(); w.close(); console.log("снимки готовы");
