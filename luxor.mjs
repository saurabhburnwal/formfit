// The sandbox receives our fixed worker code, validated options and one file.
// No user text is interpolated into executable commands.
import { LuxorSandbox } from "@luxorai/sandbox";
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const input = Buffer.concat(chunks);
const service = new LuxorSandbox();
const session = await service.createAndWait({
  name: "formfit-" + randomUUID().slice(0, 8),
  allowInbound: false,
  ...(process.env.LUXOR_SNAPSHOT_ID ? {snapshotId: process.env.LUXOR_SNAPSHOT_ID} : {}),
});
async function run(command) {
  const result = await session.exec("bash", {args: ["-lc", command], timeoutMs: 60000});
  if (result.exitCode !== 0) throw new Error("FormFit worker failed");
}
try {
  await run("mkdir -p formfit");
  for (const file of ["formfit/__init__.py", "formfit/rules.py", "formfit/convert.py"]) {
    await session.writeFile(file, await readFile(file));
  }
  if (!process.env.LUXOR_SNAPSHOT_ID) {
    await run("python3 -m venv .fit && .fit/bin/pip install -q Pillow==13.0.0 pypdfium2==5.15.2");
  }
  await session.writeFile("source.bin", input);
  await session.writeFile("rules.json", process.argv[2]);
  await run('.fit/bin/python -m formfit.convert "$(cat rules.json)" <source.bin >result.bin');
  process.stdout.write(await session.readFile("result.bin"));
} finally {
  await session.close();
}
