// node shot.js outdir spec.json : spec = [{name,file,lang,code,top,font,size,theme,term,cursor}]
const {chromium}=require('playwright'),fs=require('fs'),hl=require('./node_modules/highlight.js');
const esc=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;');
const f=(n)=>fs.readFileSync(`node_modules/@fontsource/${n}/files/${n}-latin-400-normal.woff2`).toString('base64');
(async()=>{const [,,out,spec]=process.argv;fs.mkdirSync(out,{recursive:true});const b=await chromium.launch();
for(const s of JSON.parse(fs.readFileSync(spec))){const p=await b.newPage({viewport:{width:1920,height:1080}});
const lines=s.code.replace(/\n$/,'').split('\n'),lh=Math.round(s.size*1.5),dark=s.theme!='light';
const rowsH=s.term?700:960,n=Math.floor(rowsH/lh),view=lines.slice(s.top,s.top+n);
const css=fs.readFileSync(`node_modules/highlight.js/styles/${dark?'vs2015':'github'}.css`,'utf8');
await p.setContent(`<style>${css}@font-face{font-family:M;src:url(data:font/woff2;base64,${f(s.font||'jetbrains-mono')})}
body{margin:0;background:${dark?'#1e1e1e':'#fff'};color:${dark?'#ccc':'#333'};font:13px sans-serif}
.t{height:30px;background:${dark?'#323233':'#ddd'};text-align:center;line-height:30px}.act{position:absolute;top:30px;left:0;width:48px;height:1026px;background:${dark?'#333':'#2c2c2c'}}
.s{position:absolute;top:30px;left:48px;width:250px;height:1026px;background:${dark?'#252526':'#f3f3f3'};line-height:22px}.s div{padding-left:22px}
.tabs{position:absolute;top:30px;left:298px;right:0;height:35px;background:${dark?'#252526':'#ececec'}}.tabs span{display:inline-block;padding:0 24px;line-height:35px;background:${dark?'#1e1e1e':'#fff'}}.tabs span+span{background:${dark?'#2d2d2d':'#ececec'};color:#888}
pre{position:absolute;margin:0;font:${s.size}px/${lh}px M;white-space:pre}.g{left:298px;top:88px;width:64px;text-align:right;color:#858585}.c{left:390px;top:88px}.c code{padding:0!important;background:none!important;font:inherit}
.crumb{position:absolute;top:66px;left:320px;color:#888}.term{position:absolute;left:298px;right:0;top:790px;height:266px;border-top:1px solid #555;background:${dark?'#1e1e1e':'#fff'}}.term pre{left:22px;top:34px}.term b{position:absolute;left:22px;top:8px;font-weight:400;font-size:12px}
.bar{position:absolute;bottom:0;left:0;right:0;height:24px;background:#007acc;color:#fff;line-height:24px;padding-left:12px}</style>
<div class=t>${s.file} - demo - Visual Studio Code</div><div class=act></div><div class=s><div>EXPLORER</div><div>DEMO</div><div>node_modules</div><div>${s.file}</div><div>package.json</div><div>README.md</div></div>
<div class=tabs><span>${s.file}</span><span>package.json</span></div><div class=crumb>demo &gt; ${s.file}</div>
<pre class=g>${view.map((_,i)=>s.top+i+1).join('\n')}</pre><pre class=c><code class=hljs>${hl.highlight(view.join('\n'),{language:s.lang}).value}</code></pre>
${s.term?`<div class=term><b>PROBLEMS &nbsp; OUTPUT &nbsp; TERMINAL</b><pre>${esc(s.term)}</pre></div>`:''}<div class=bar>main &nbsp; Ln ${s.top+5}, Col 1 &nbsp; Spaces: 2 &nbsp; UTF-8</div>`);
await p.evaluate(()=>document.fonts.ready);await p.screenshot({path:`${out}/${s.name}.png`});await p.close()}await b.close()})()
