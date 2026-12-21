import { readFileSync } from 'node:fs';
import { LuauState } from 'luau-web';

const read = name => readFileSync(new URL(name + '.luau', import.meta.url), 'utf8');
const vm = await LuauState.createAsync();
try {
  for (const name of ['Engine', 'Main', 'Delivery', 'StridePlayback', 'Player', 'test']) {
    vm.loadstring(read(name), name, true);
  }
  const engine = read('Engine');
  const start = engine.indexOf('local function chooseTorso(');
  const end = engine.indexOf('local function infer(', start);
  if (start < 0 || end <= start) throw new Error('Missing torso selector');
  await vm.loadstring(engine.slice(start, end) + read('torso_test'), 'torso', true)();
  console.log('Stride Luau compilation and torso tests passed');
} finally {
  vm.destroy();
}
