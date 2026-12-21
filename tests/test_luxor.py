"""Test the Luxor bridge against a temporary stand-in for the Node SDK."""
from io import BytesIO
from pathlib import Path
import shutil
import sys

from PIL import Image
import pytest

from formfit import service
from formfit.rules import parse


@pytest.mark.skipif(not shutil.which("node"), reason="Node is optional for local processing")
def test_sandbox_bridge(tmp_path, monkeypatch):
    source = Path("web/assets/portrait.png").read_bytes()
    shutil.copy("luxor.mjs", tmp_path)
    shutil.copytree("formfit", tmp_path / "formfit")
    sdk = tmp_path / "node_modules/@luxorai/sandbox"
    sdk.mkdir(parents=True)
    (sdk / "package.json").write_text('{"type":"module","main":"index.js"}')
    (sdk / "index.js").write_text("""
        import {writeFile,readFile,mkdir} from "node:fs/promises";
        import {execFileSync} from "node:child_process";
        import {openSync,closeSync} from "node:fs";
        export class LuxorSandbox {
          async createAndWait(opts) {
            if (opts.allowInbound !== false) throw Error("unexpected inbound");
            await mkdir("vm/formfit",{recursive:true});
            return {
              async writeFile(name, value) { await writeFile("vm/"+name,value); },
              async readFile(name) {
                if (name !== "result.bin") throw Error("unexpected result name");
                return await readFile("vm/"+name);
              },
              async exec(cmd, {args}) {
                if (args[1].includes("formfit.convert")) {
                  const input=openSync("vm/source.bin","r"), output=openSync("vm/result.bin","w");
                  try {
                    execFileSync(process.env.TEST_PYTHON,["-m","formfit.convert",await readFile("vm/rules.json","utf8")],
                      {cwd:"vm",stdio:[input,output,"inherit"],timeout:5000});
                  } finally {closeSync(input);closeSync(output);}
                }
                return {exitCode:0};
              },
              async close() { await writeFile("closed","ok"); }
            };
          }
        }
    """)
    monkeypatch.setenv("LUXOR_API_KEY", "lx_testing")
    monkeypatch.setenv("TEST_PYTHON", sys.executable)
    monkeypatch.setenv("FORMFIT_WORKER","luxor")
    monkeypatch.setattr(service, "ROOT", tmp_path)
    data, info = service.run_worker(source, parse("10 x 10 JPG"))
    assert Image.open(BytesIO(data)).size == (10, 10)
    assert len(data) == info["bytes"] and info["worker"] == "Luxor"
    assert (tmp_path / "closed").read_text() == "ok"
