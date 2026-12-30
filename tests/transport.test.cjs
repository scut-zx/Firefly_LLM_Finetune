const test = require('node:test');
const assert = require('node:assert/strict');
const {eventSender} = require('../firefly/ui/transport.js');

const op = {kind: 'chat', revision: 4, text: 'hello'};
const reply = status => ({status, json:async () => ({revision: 5})});

for (const mode of ['disconnect', 'incomplete', 'busy', 'timeout']) {
  test('same key and body after ' + mode, async () => {
    const calls = [];
    const send = eventSender(async (url, opts) => {
      calls.push(opts.body);
      if (calls.length > 1) return reply(200);
      if (mode === 'disconnect') throw Error('disconnected');
      if (mode === 'incomplete') return {status:200, json:async () => {throw Error('EOF')}};
      if (mode === 'timeout') return new Promise((resolve,reject) => {
        opts.signal.addEventListener('abort', () => reject(Error('timeout')));
      });
      return reply(503);
    }, () => 'key-' + calls.length, 20);
    assert.equal((await send(op)).data.revision, 5);
    assert.equal(calls.length, 2);
    assert.equal(calls[0], calls[1]);
    assert.deepEqual(JSON.parse(calls[0]), {...op, request_id:'key-0'});
  });
}
test('manual resubmit reuses unresolved key, never auto-retry conflicts', async () => {
  const ids = [];
  const send = eventSender(async (url, opts) => {
    ids.push(JSON.parse(opts.body).request_id);
    if (ids.length <= 2) throw Error('network');
    return reply(409);
  }, () => String(ids.length));
  await assert.rejects(send(op));
  assert.equal((await send(op)).res.status, 409);
  await send({...op, revision: 5});
  assert.deepEqual(ids, ['0','0','0','3']);
});
