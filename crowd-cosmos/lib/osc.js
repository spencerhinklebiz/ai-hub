// Minimal OSC 1.0 message encoder (float and string args) for sending crowd values to Resolume etc.
function pad4(buf) {
  const len = Math.ceil((buf.length + 1) / 4) * 4;
  const out = Buffer.alloc(len);
  buf.copy(out);
  return out;
}

function encode(address, args) {
  const parts = [pad4(Buffer.from(address))];
  let tags = ',';
  const data = [];
  for (const a of args || []) {
    if (typeof a === 'number') {
      tags += 'f';
      const b = Buffer.alloc(4);
      b.writeFloatBE(a);
      data.push(b);
    } else {
      tags += 's';
      data.push(pad4(Buffer.from(String(a))));
    }
  }
  parts.push(pad4(Buffer.from(tags)));
  return Buffer.concat(parts.concat(data));
}

function decode(buf) {
  let i = 0;
  const readStr = () => {
    const end = buf.indexOf(0, i);
    const s = buf.toString('utf8', i, end);
    i = Math.ceil((end + 1) / 4) * 4;
    return s;
  };
  const address = readStr();
  const tags = readStr().slice(1);
  const args = [];
  for (const t of tags) {
    if (t === 'f') { args.push(buf.readFloatBE(i)); i += 4; } else if (t === 's') args.push(readStr());
  }
  return { address, args };
}

module.exports = { encode, decode };
