const fs = require('node:fs');
const path = require('node:path');

const srcDir = path.resolve(__dirname, '..', 'src');
const exts = new Set(['.ts', '.tsx', '.css', '.html']);
const colorPattern = /#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(|\bhsla?\s*\(/g;

function walk(dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...walk(full));
    } else if (exts.has(path.extname(entry.name))) {
      results.push(full);
    }
  }
  return results;
}

const offenders = [];

for (const file of walk(srcDir)) {
  const lines = fs.readFileSync(file, 'utf8').split(/\r?\n/);
  let inTokenBlock = false;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.includes('/* tokens:start */')) {
      inTokenBlock = true;
      continue;
    }
    if (line.includes('/* tokens:end */')) {
      inTokenBlock = false;
      continue;
    }
    if (inTokenBlock) continue;

    const matches = line.match(colorPattern);
    if (matches) {
      const rel = path.relative(path.resolve(__dirname, '..'), file).replace(/\\/g, '/');
      offenders.push(`${rel}:${i + 1}: ${matches.join(', ')} | ${line.trim()}`);
    }
  }
}

if (offenders.length > 0) {
  console.error(`Found ${offenders.length} colour literal line(s) outside token blocks:`);
  for (const o of offenders) {
    console.error(`  ${o}`);
  }
  process.exit(1);
}

console.log('check:hex passed: 0 colour literals outside token blocks.');
