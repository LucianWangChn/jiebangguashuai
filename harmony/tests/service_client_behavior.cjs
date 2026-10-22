// Executes the real ServiceClient.ets via TypeScript syntax transpilation.
// This is a JS behavior test with mocked OHOS HTTP/AppStorage, not ArkTS type
// checking, a HAP build, platform HTTP validation, or a tablet/device test.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const argument = process.argv.indexOf('--typescript');
let ts;
try {
  ts = argument >= 0 ? require(path.resolve(process.argv[argument + 1])) : require('typescript');
} catch (_) {
  process.stderr.write('DEPENDENCY_MISSING: pass --typescript <external typescript.js> or install typescript externally\n');
  process.exit(2);
}
const source = fs.readFileSync(path.join(__dirname, '../entry/src/main/ets/services/ServiceClient.ets'), 'utf8');
const compiled = ts.transpileModule(source, {
  fileName: 'ServiceClient.ts', reportDiagnostics: true,
  compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS }
});
assert.equal((compiled.diagnostics || []).filter(d => d.category === ts.DiagnosticCategory.Error).length, 0,
  'TypeScript syntax transpilation failed (not an ArkTS type check)');

function record(id = 'service1', values = {}) {
  return { service_id: id, principal: 'alice', version: 1, plan_revision: 1,
    status: 'PENDING_CONFIRMATION', nonce: 'server-nonce', confirmation_expires_at: 2000000000,
    execute_after: 1900000000, execute_before: 2000000000,
    steps: [{ step_id: 'control', device_id: 'light1', text: '开灯', status: 'PENDING' }],
    last_action_id: null, ...values };
}
function deferred() {
  let resolve, reject;
  const promise = new Promise((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject };
}
function fixture() {
  const config = new Map();
  const requests = [], handlers = [];
  let destroyed = 0;
  const http = { RequestMethod: { POST: 'POST', GET: 'GET' }, createHttp() {
    return { request(url, options) {
      const call = { url, ...options };
      requests.push(call);
      assert.ok(handlers.length, 'Unexpected request: ' + options.method);
      return Promise.resolve().then(() => handlers.shift()(call));
    }, destroy() { destroyed += 1; } };
  } };
  const context = { exports: {}, require(name) {
    assert.equal(name, '@ohos.net.http'); return { default: http };
  }, AppStorage: { get(key) { return config.get(key); } } };
  vm.runInNewContext(compiled.outputText, context, { filename: 'ServiceClient.transpiled.cjs' });
  const client = new context.exports.ServiceClient();
  function deploy(values = {}) {
    const settings = { baseUrl: 'https://agent.example', serviceToken: 'test-only-independent-token-00001',
      principal: 'alice', lightingDeviceId: 'light1', ...values };
    for (const [key, value] of Object.entries(settings)) config.set('jbg.productAgent.' + key, value);
  }
  deploy();
  function reply(value, code = 200) {
    handlers.push(() => ({ responseCode: code, result: typeof value === 'string' ? value : JSON.stringify(value) }));
  }
  return { client, requests, handlers, deploy, reply, destroyed: () => destroyed,
    response: value => ({ responseCode: 200, result: JSON.stringify(value) }) };
}

const tests = [];
function test(name, run) { tests.push({ name, run }); }
const uncertain = /提交结果待确认/;

test('create sends only a natural-language single-step plan to Product Agent', async () => {
  const f = fixture(); f.reply(record(), 201);
  const result = await f.client.create('service1', '  开灯  ');
  assert.equal(result.service_id, 'service1'); assert.equal(f.client.pendingServiceId(), '');
  const sent = f.requests[0];
  assert.equal(sent.url, 'https://agent.example/api/v1/services');
  assert.equal(sent.method, 'POST');
  assert.equal(sent.header.Authorization, 'Bearer test-only-independent-token-00001');
  assert.deepEqual(JSON.parse(sent.extraData), { service_id: 'service1', principal: 'alice',
    steps: [{ step_id: 'control', device_id: 'light1', text: '开灯' }] });
  assert.equal(f.destroyed(), 1);
});

test('query refuses a response for another principal', async () => {
  const f = fixture(); f.reply(record('service1', { principal: 'bob' }));
  await assert.rejects(f.client.get('service1'), /身份/); assert.equal(f.destroyed(), 1);
});

test('a mismatched create response keeps the original service ID', async () => {
  const f = fixture(); f.reply(record('service1', { principal: 'bob' }), 201);
  await assert.rejects(f.client.create('service1', '开灯'), uncertain);
  assert.equal(f.client.pendingServiceId(), 'service1');
});

test('a create response must describe the requested plan', async () => {
  const f = fixture(); f.reply(record('service1', { steps: [
    { step_id: 'control', device_id: 'light1', text: '关灯', status: 'PENDING' }] }), 201);
  await assert.rejects(f.client.create('service1', '开灯'), uncertain);
  assert.equal(f.client.pendingServiceId(), 'service1');
});

for (const mode of ['network', 'server', 'malformed']) {
  test('uncertain create ' + mode + ' has no retry and recovers by GET of the same ID', async () => {
    const f = fixture();
    if (mode === 'network') f.handlers.push(() => Promise.reject(new Error('offline')));
    else f.reply(mode === 'server' ? '{}' : '{invalid', mode === 'server' ? 503 : 201);
    await assert.rejects(f.client.create('service1', '开灯'), uncertain);
    assert.equal(f.client.pendingServiceId(), 'service1');
    await assert.rejects(f.client.create('other', '开灯'), /上次提交/);
    await assert.rejects(f.client.get('other'), /原服务/);
    assert.equal(f.requests.length, 1, 'must not retry a POST or allocate another plan');
    f.reply(record());
    const recovered = await f.client.get('service1');
    assert.equal(recovered.service_id, 'service1'); assert.equal(f.client.pendingServiceId(), '');
    assert.equal(f.requests[1].method, 'GET');
    assert.equal(f.requests[1].url, 'https://agent.example/api/v1/services?service_id=service1&principal=alice');
    assert.equal(f.destroyed(), 2);
  });
}

test('GET cannot resolve an uncertain creation using a different existing plan', async () => {
  const f = fixture(); f.reply('{}', 503);
  await assert.rejects(f.client.create('service1', '开灯'), uncertain);
  f.reply(record('service1', { steps: [{ step_id: 'control', device_id: 'other', text: '开灯', status: 'PENDING' }] }));
  await assert.rejects(f.client.get('service1'), /不同计划/);
  assert.equal(f.client.pendingServiceId(), 'service1');
});

test('explicit 4xx rejects create without automatic retry', async () => {
  const f = fixture(); f.reply('{}', 409);
  await assert.rejects(f.client.create('service1', '开灯'), /HTTP 409/);
  assert.equal(f.client.pendingServiceId(), ''); assert.equal(f.requests.length, 1);
});

test('404 GET keeps an uncertain creation and never recreates it', async () => {
  const f = fixture(); f.reply('{}', 503);
  await assert.rejects(f.client.create('service1', '开灯'), uncertain);
  f.reply('{}', 404); await assert.rejects(f.client.get('service1'), /HTTP 404/);
  assert.equal(f.client.pendingServiceId(), 'service1');
  assert.equal(f.requests.filter(r => r.method === 'POST').length, 1);
});

test('a fresh client recovers an existing service using GET only', async () => {
  const f = fixture(); f.reply(record('saved-service', { status: 'CONFIRMED', last_action_id: 'phone-approved' }));
  const saved = await f.client.get('saved-service');
  assert.equal(saved.status, 'CONFIRMED'); assert.equal(saved.last_action_id, 'phone-approved');
  assert.equal(f.requests.length, 1); assert.equal(f.requests[0].method, 'GET');
});

test('deployment switch rejects an old response without clearing the new pending POST', async () => {
  const f = fixture(), old = deferred(), fresh = deferred();
  f.handlers.push(() => old.promise);
  const prior = f.client.create('service1', '开灯');
  // Attach rejection handler before releasing a deferred result.
  const rejected = assert.rejects(prior, uncertain);
  await Promise.resolve();
  f.deploy({ principal: 'bob', serviceToken: 'test-only-independent-token-00002' });
  assert.equal(f.client.configurationReady(), true);
  f.handlers.push(() => fresh.promise);
  const next = f.client.create('service2', '开灯');
  await Promise.resolve();
  old.resolve(f.response(record())); await rejected;
  assert.equal(f.client.pendingServiceId(), 'service2');
  fresh.resolve(f.response(record('service2', { principal: 'bob' })));
  assert.equal((await next).principal, 'bob'); assert.equal(f.client.pendingServiceId(), '');
});

for (const boundary of ['other-deployment', 'cleared-config']) {
  test('A to boundary to A never revives a stale response: ' + boundary, async () => {
    const f = fixture(), old = deferred(); f.handlers.push(() => old.promise);
    const rejected = assert.rejects(f.client.get('service1'), /部署/);
    await Promise.resolve();
    f.deploy(boundary === 'cleared-config' ? { serviceToken: '' } : { baseUrl: 'https://other.example' });
    assert.equal(f.client.configurationReady(), boundary !== 'cleared-config');
    f.deploy(); assert.equal(f.client.configurationReady(), true);
    old.resolve(f.response(record())); await rejected;
    assert.equal(f.destroyed(), 1);
  });
}

for (const action of ['APPROVE', 'DENY', 'EXECUTE']) {
  test(action + ' binds revision, nonce, identity, and server action receipt', async () => {
    const f = fixture(); const reviewed = record('service1', { status: action === 'EXECUTE' ? 'CONFIRMED' : 'PENDING_CONFIRMATION' });
    f.handlers.push(call => {
      const body = JSON.parse(call.extraData);
      assert.equal(call.url, 'https://agent.example/api/v1/service-actions');
      assert.equal(body.action, action); assert.equal(body.service_id, 'service1');
      assert.equal(body.principal, 'alice'); assert.equal(body.plan_revision, 1);
      assert.equal(body.nonce, reviewed.nonce); assert.match(body.action_id, /^tablet-[a-z0-9]+-[a-z0-9]+$/);
      assert.equal(f.client.pendingActionId(), body.action_id);
      assert.equal(Object.keys(body).length, 6, 'client must not supply trusted client_id/source');
      return f.response(record('service1', { status: action === 'DENY' ? 'DENIED' : 'SUCCESS', last_action_id: body.action_id }));
    });
    await f.client.decide(reviewed, action);
    assert.equal(f.client.pendingServiceId(), ''); assert.equal(f.client.pendingActionId(), '');
  });
}

test('unknown action keeps exact action ID until GET confirms its receipt', async () => {
  const f = fixture(); f.handlers.push(() => Promise.reject(new Error('response lost')));
  await assert.rejects(f.client.decide(record(), 'APPROVE'), uncertain);
  const actionId = f.client.pendingActionId(); assert.ok(actionId);
  assert.equal(JSON.parse(f.requests[0].extraData).action_id, actionId);
  await assert.rejects(f.client.decide(record(), 'DENY'), /未确认操作/);
  f.reply(record()); await f.client.get('service1');
  assert.equal(f.client.pendingActionId(), actionId, 'old PENDING state cannot prove receipt');
  f.reply(record('service1', { status: 'CONFIRMED', last_action_id: actionId }));
  await f.client.get('service1'); assert.equal(f.client.pendingActionId(), '');
  assert.equal(f.requests.filter(r => r.method === 'POST').length, 1);
});

test('HTTP success without the action receipt remains uncertain', async () => {
  const f = fixture(); f.reply(record('service1', { status: 'CONFIRMED' }));
  await assert.rejects(f.client.decide(record(), 'APPROVE'), uncertain);
  assert.ok(f.client.pendingActionId()); assert.equal(f.client.pendingServiceId(), 'service1');
});

test('explicit 4xx action rejection clears its pending identity', async () => {
  const f = fixture(); f.reply('{}', 409);
  await assert.rejects(f.client.decide(record(), 'APPROVE'), /HTTP 409/);
  assert.equal(f.client.pendingActionId(), ''); assert.equal(f.client.pendingServiceId(), '');
  assert.equal(f.requests.length, 1);
});

test('an old GET cannot clear an action submitted after that GET started', async () => {
  const f = fixture(), lookup = deferred(); f.handlers.push(() => lookup.promise);
  const query = f.client.get('service1'); await Promise.resolve();
  f.handlers.push(() => Promise.reject(new Error('response lost')));
  await assert.rejects(f.client.decide(record(), 'APPROVE'), uncertain);
  const actionId = f.client.pendingActionId();
  lookup.resolve(f.response(record('service1', { status: 'DENIED' }))); await query;
  assert.equal(f.client.pendingActionId(), actionId);
});

test('foreign principal and unsupported action fail before any HTTP call', async () => {
  const f = fixture();
  await assert.rejects(f.client.decide(record('service1', { principal: 'bob' }), 'APPROVE'), /身份/);
  await assert.rejects(f.client.decide(record(), 'DELETE'), /不支持/);
  assert.equal(f.requests.length, 0);
});

test('missing independent service token fails closed before networking', async () => {
  const f = fixture(); f.deploy({ serviceToken: '' });
  assert.equal(f.client.configurationReady(), false);
  await assert.rejects(f.client.create('service1', '开灯'), /未配置/);
  assert.equal(f.requests.length, 0);
});

test('malformed service state never reaches a successful GET result', async () => {
  const f = fixture();
  for (const change of [{ version: 1.5 }, { status: 'MADE_UP' }, { execute_before: 1 },
    { steps: [] }, { last_action_id: 3 }, { confirmation_expires_at: 'soon' }]) {
    f.reply(record('service1', change));
    await assert.rejects(f.client.get('service1'), /格式/);
  }
});

(async () => {
  let passed = 0;
  for (const { name, run } of tests) {
    try { await run(); passed += 1; process.stdout.write('PASS ' + name + '\n'); }
    catch (error) { process.stderr.write('FAIL ' + name + '\n' + error.stack + '\n'); process.exitCode = 1; }
  }
  process.stdout.write('SERVICE_CLIENT_BEHAVIOR ' + passed + '/' + tests.length +
    ' (TypeScript syntax transpilation + mocked OHOS behavior; ArkTS/HAP/device NOT_RUN)\n');
})();
