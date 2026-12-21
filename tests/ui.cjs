// Run the actual UI against the conversion worker without starting a server.
const {JSDOM} = require("jsdom");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {execFileSync} = require("node:child_process");
const dom = new JSDOM(fs.readFileSync("web/index.html","utf8"), {
  url:"http://localhost/", runScripts:"outside-only"
});
const w = dom.window, $ = id => w.document.getElementById(id);
w.HTMLDialogElement.prototype.showModal = function () {this.open = true;};
w.HTMLDialogElement.prototype.close = function () {this.open = false; this.onclose?.();};
w.File = File;
w.Blob = Blob;
w.URL.createObjectURL = URL.createObjectURL;
w.URL.revokeObjectURL = URL.revokeObjectURL;
function runPython(script, argument, input = "") {
  const dir = fs.mkdtempSync(require("node:path").join(require("node:os").tmpdir(),"formfit-test-"));
  fs.writeFileSync(dir+"/sample",input);
  const source = fs.openSync(dir+"/sample","r"), dest = fs.openSync(dir+"/output","w");
  let out;
  try {
    execFileSync(process.env.PYTHON || ".venv/bin/python",
      ["-c",script,argument], {stdio:[source,dest,"inherit"],timeout:10000,
        env:{...process.env, FORMFIT_WORKER:"local", NEBIUS_API_KEY:""}});
    out = fs.readFileSync(dir+"/output");
  } finally {
    fs.closeSync(source);
    fs.closeSync(dest);
    fs.rmSync(dir,{recursive:true});
  }
  return out;
}
w.fetch = async function(url, opts) {
  if (url === "/api/status") return Response.json({reader:"Nebius",worker:"Local",number:"+12025550123"});
  if (url === "/assets/portrait.png") return new Response(fs.readFileSync("web" + url));
  if (url === "/api/requirements") return Response.json({rules:{format:"JPEG",height:230,width:200,max_bytes:50000},
    nebius:{model:"test/vision",latencyMs:123,total_tokens:120,tokensPerSec:20}});
  if (url === "/api/turns") return Response.json({turns:[
    {direction:"inbound",text:"START",timestamp:"2026-12-21T10:00:00Z"}
  ]});
  if (url === "/api/brain") {
    const script = `
import sys,httpx
from formfit.app import app
from tests.test_formfit import run
async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
        response = await client.post("/api/brain", content=sys.argv[1].encode())
        response.raise_for_status()
        sys.stdout.buffer.write(response.content)
run(main())
`;
    return new Response(runPython(script, opts.body));
  }
  assert.equal(url, "/api/fit");
  const input = Buffer.from(await opts.body.arrayBuffer());
  const script = `
import json,sys
from formfit.convert import convert
from formfit.rules import parse,Rules
options=json.loads(sys.argv[1])
rules=parse(options["text"]) if "text" in options else Rules(**options)
result,info=convert(sys.stdin.buffer.read(), rules)
sys.stdout.buffer.write(json.dumps(info).encode()+b"\\n"+result)
`;
  const out = runPython(script, decodeURIComponent(opts.headers["X-FormFit"]), input);
  const index = out.indexOf(10);
  return new Response(out.subarray(index+1), {headers:{"X-FormFit-Result":out.subarray(0,index).toString()}});
};
w.HTMLCanvasElement.prototype.getContext = () => ({scale(){},fillRect(){},drawImage(){}});
w.eval(["app", "crop"].map(name => fs.readFileSync("web/assets/"+name+".js","utf8")).join("\n"));
async function main() {
  const tab = name => w.document.querySelector('[aria-controls="' + name + '"]').click();
  await $("submit").onclick();
  assert.match($("feedback").textContent,/Upload/);
  await $("sample").onclick();
  assert.equal($("fileName").textContent,"portrait.png");
  assert.equal($("drop").hidden,true);
  await $("submit").onclick();
  assert.ok($("result").open, $("feedback").textContent);
  assert.match($("stats").textContent,/200 × 230/);
  const result = await fetch($("download").href);
  const bytes = await result.arrayBuffer();
  assert.ok(bytes.byteLength >= 20000 && bytes.byteLength <= 50000);
  assert.equal($("download").download,"formfit.jpg");
  $("result").close();
  tab("manual");
  Object.defineProperties($("previewImg"), {naturalWidth:{value:600},naturalHeight:{value:400}});
  $("previewImg").onload();
  $("max_bytes").value = "50";
  await $("previewCrop").onclick();
  assert.ok($("framing").open);
  $("padPhoto").click();
  assert.match($("cropNote").textContent, /97 px/);
  $("cropWidth").value = "0";
  $("cropWidth").oninput();
  assert.ok($("applyCrop").disabled);
  assert.equal($("outputSize").textContent, "200 × 230");
  $("undoCrop").click();
  assert.equal($("cropWidth").value, "200");
  assert.match($("cropNote").textContent, /97 px/);
  $("applyCrop").click();
  assert.equal($("resize").value, "pad");
  assert.equal($("max_bytes").value, "50");
  $("max_bytes").value = "";
  $("format").value = "PNG";
  $("width").value = "400";
  $("height").value = "250";
  await $("submit").onclick();
  assert.match($("stats").textContent,/400 × 250/);
  assert.equal($("download").download,"formfit.png");
  $("result").close();
  tab("screen");
  $("screenDrop").ondrop({preventDefault(){}, dataTransfer:{files:[new File(["test"],"test.png")]}});
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(!$("manual").hidden && $("max_bytes").value === "50");
  assert.match($("readerProof").textContent,/test\/vision · 123 ms/);
  await $("submit").onclick();
  assert.match($("stats").textContent,/test\/vision/);
  assert.match($("stats").textContent,/123 ms/);
  $("reset").click();
  assert.ok($("readerProof").hidden);
  assert.ok(!$("drop").hidden && $("describe").hidden === false);
  const fetchNormally = w.fetch;
  w.fetch = async (url, opts) => {
    if (url === "/assets/requirements.png") return new Response(fs.readFileSync("web" + url));
    if (url === "/api/requirements") return Response.json({
      rules:{format:"JPEG",height:230,width:200,max_bytes:50000},reader:"Basic OCR",nebius:null
    });
    return fetchNormally(url, opts);
  };
  tab("screen");
  await $("readExample").onclick();
  assert.match($("feedback").textContent,/Basic OCR/);
  assert.ok($("readerProof").hidden && !$("readerProof").textContent);
  assert.equal($("width").value,"200");
  w.fetch = fetchNormally;
  $("reset").click();
  await $("sample").onclick();
  w.document.querySelectorAll(".chips button")[2].click();
  await $("submit").onclick();
  assert.equal($("download").download,"formfit.pdf");
  $("reset").click();
  assert.equal($("sms").href,"sms:+12025550123?&body=START");
  w.document.querySelector("button.imessage").click();
  await $("chatStart").onclick();
  assert.match($("chat").textContent,/Attach a photo/);
  $("chatSample").click();
  const send = () => $("compose").onsubmit({preventDefault(){}});
  await send();
  assert.equal($("message").value,"Yes");
  $("message").value = "under 40 KB instead";
  await send();
  assert.match($("chat").textContent,/up to 40 KB/);
  await send();
  const file = $("chat").querySelector("a[download]");
  assert.ok(file, $("chat").textContent);
  assert.ok((await (await fetch(file.href)).arrayBuffer()).byteLength <= 40000);
  $("liveView").click();
  await new Promise(resolve => setImmediate(resolve));
  assert.match($("turns").textContent,/START/);
  $("tryView").click();
  $("chatReset").click();
  assert.equal($("chat").children.length,1);
  let uploads = 0;
  const ownFile = new File([fs.readFileSync("web/assets/portrait.png")],"personal.png",{type:"image/png"});
  w.fetch = async (url, opts) => {
    if (url === "/api/brain") {
      assert.ok(!opts.body.includes(ownFile.name));
      assert.ok(opts.body.length < 1000);
    }
    if (url === "/api/fit") {
      uploads++;
      assert.equal(opts.body, ownFile);
    }
    return fetchNormally(url, opts);
  };
  const attach = f => $("chatAttach").ondrop({preventDefault(){},dataTransfer:{files:[f]}});
  attach(new File(["bad"],"text.txt"));
  assert.ok($("attachment").hidden);
  attach(ownFile);
  assert.equal($("attachmentName").textContent, ownFile.name);
  assert.ok(!$("attachment").hidden && $("chatSample").hidden);
  $("chatRemove").click();
  assert.ok($("attachment").hidden && !$("chatSample").hidden);
  attach(ownFile);
  await send();
  assert.equal($("message").value, "Yes");
  $("message").value = "under 40 KB instead";
  await send();
  assert.equal(uploads, 0);
  await send();
  assert.equal(uploads, 1);
  const download = $("chat").querySelector("a[download]");
  assert.equal(download.download, "formfit.jpg");
  assert.ok((await (await fetch(download.href)).arrayBuffer()).byteLength <= 40000);
  assert.ok($("attachment").hidden && !$("attachmentName").textContent);
  attach(ownFile);
  $("message").value = "CANCEL";
  await send();
  assert.ok($("attachment").hidden);
  assert.equal(uploads, 1);
  console.log("UI checks passed for conversions, crop preview, screenshot telemetry, START, personal uploads, corrections, downloads and recent messages.");
}
main().catch(e=>{console.error(e);process.exitCode=1});
