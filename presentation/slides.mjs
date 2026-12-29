// Слайды в PDF: node presentation/shots.mjs, затем node presentation/slides.mjs
import {readFileSync, writeFileSync, rmSync} from "node:fs"; import {join} from "node:path"; import {chrome, files, sleep, HERE, ROOT} from "./chrome.mjs";
const made = join(HERE, "slides.build.html"); writeFileSync(made, readFileSync(join(HERE, "slides.html"), "utf8").replace("@@TRAIN@@", () => readFileSync(join(HERE, "shots/story.svg.html"), "utf8").replace(/href="[^"]*"/g, "")));
const s = await files(ROOT), c = await chrome({width: 1920, height: 1080});
await c.go(s.base + "/presentation/slides.build.html"); await c.run("document.fonts.ready.then(()=>1)"); await sleep(600);
const over = await c.run(`[...document.querySelectorAll('section')].map(s=>[s.id, Math.max(0,...[...s.querySelectorAll('*:not(img):not(svg *)')].filter(e=>!e.closest('figure')).map(e=>Math.max(e.getBoundingClientRect().bottom-s.getBoundingClientRect().bottom, e.getBoundingClientRect().right-s.getBoundingClientRect().right)))])`);
if (over.some(x => x[1] > 0)) console.log("вышло за край:", JSON.stringify(over));
const {data} = await c.send("Page.printToPDF", {printBackground: true, preferCSSPageSize: true}); writeFileSync(join(HERE, "TRACE_Lite.pdf"), Buffer.from(data, "base64"));
if (process.argv[2]) for (let i = 0; i < 5; i++) writeFileSync(join(process.argv[2], `slide${i + 1}.jpg`), await c.shot({format: "jpeg", quality: 80, captureBeyondViewport: true, clip: {x: 0, y: i * 1080, width: 1920, height: 1080, scale: .5}}));
await c.close(); s.close(); rmSync(made); console.log("presentation/TRACE_Lite.pdf");
