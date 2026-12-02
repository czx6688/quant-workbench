// Run through check-research-flow.py so all writes go to a fresh disposable database.
const assert = require('node:assert/strict');
const {chromium} = require('playwright');

const days = [];
for (let d = new Date('2024-01-02T00:00:00Z'); days.length < 30; d.setUTCDate(d.getUTCDate()+1)) {
  if (![0, 6].includes(d.getUTCDay())) days.push(d.toISOString().slice(0, 10));
}
const symbol = n => 'SH.' + (600000 + n);
const close = (i, n) => n === 0 && i % 2 === 1 ? 1010 : 1000;
const files = Array.from({length: 21}, (_, n) => {
  const columns = n === 0 ? [5, 4, 3, 0, 2, 1] : [0, 1, 2, 3, 4, 5];
  const line = cells => columns.map(column => cells[column]).join(',');
  const lines = [line(['date', 'open', 'high', 'low', 'close', 'volume'])];
  for (let i = n === 20 ? 1 : 0; i < days.length; i++) {
    const o = close(Math.max(i-1, 0), n), c = close(i, n);
    lines.push(line([days[i], o/100, Math.max(o,c)/100, Math.min(o,c)/100, c/100, 100000]));
  }
  return {name: symbol(n)+'.csv', mimeType: 'text/csv', buffer: Buffer.from(lines.join('\n'))};
});

async function pickFactor(page, name, tab = '基础因子') {
  await page.getByRole('button', {name: '选择打分因子', exact: true}).click();
  const picker = page.getByRole('dialog', {name: '选择打分因子'});
  await picker.getByRole('tab', {name: tab, exact: true}).click();
  await picker.getByRole('button', {name, exact: true}).click();
  await picker.getByRole('button', {name: '应用选择', exact: true}).click();
  await picker.waitFor({state: 'hidden'});
}
const factorResults = page => page.locator('.research-results').filter({
  has: page.getByRole('heading', {name: '截面结果'}),
});
const momentumName = 'N 日涨跌幅';

async function orderResults(page) {
  const manifest = await page.locator('.backtest-results a[href$="/manifest"]').getAttribute('href');
  const path = manifest.replace(/manifest$/, 'results/orders?limit=100');
  const response = await page.request.get(new URL(path, page.url()).href);
  assert(response.ok());
  return (await response.json()).items;
}

const orderKey = item => [item.signal_date, item.trade_date, item.symbol, item.side];
const feeCents = item => item.fees.commission + item.fees.sell_tax + item.fees.transfer;
const orderCells = item => [...orderKey(item), String(item.quantity), (item.price_cents/100).toFixed(2),
  (feeCents(item)/100).toFixed(2), item.reason ?? '已成交'];

async function verifyLogin(page, origin) {
  await page.getByRole('heading', {name: '登录量化工作台'}).waitFor();
  assert.equal((await page.request.get(origin + '/api/v1/datasets')).status(), 401);
  await page.getByLabel('用户名').fill('admin');
  await page.getByLabel('密码', {exact: true}).fill('123456');
  await page.getByRole('button', {name: '登录', exact: true}).click();
  await page.getByRole('navigation', {name: '主导航'}).waitFor();
  assert.equal((await page.request.get(origin + '/api/v1/datasets')).status(), 200);
  await page.getByRole('button', {name: '工作台账户 admin'}).click();
  await page.getByRole('menuitem', {name: '修改密码'}).click();
  await page.getByRole('heading', {name: '修改工作台密码'}).waitFor();
  await page.getByLabel('当前密码').fill('123456');
  const password = 'q7';
  await page.getByLabel('新密码', {exact: true}).fill(password);
  await page.getByLabel('确认新密码').fill(password);
  await page.getByRole('button', {name: '修改密码', exact: true}).click();
  await page.getByRole('navigation', {name: '主导航'}).waitFor();
  assert.equal((await page.request.get(origin + '/api/v1/datasets')).status(), 200);
  console.log('Verified anonymous denial, immediate first login and optional short password change.');
}

// Independent integer-cent ledger for this alternating single-position fixture.
function expectedResult() {
  let cash = 10000000, shares = 0, held = null, fees = 0;
  for (let i = 6; i < days.length; i++) {
    const pick = i % 2 === 0 ? 0 : 1;
    const opening = close(i-1, pick);
    const saleOpen = close(i-1, held);
    const priorEquity = cash + shares * saleOpen;
    if (shares) {
      const proceeds = shares * Math.floor(saleOpen * 999 / 1000);
      cash += proceeds - Math.round(proceeds / 1000);
      fees += Math.round(proceeds / 1000);
    }
    shares = Math.floor(priorEquity / 2 / opening / 100) * 100;
    const cost = shares * Math.ceil(opening * 1001 / 1000);
    cash -= cost + Math.round(cost / 1000);
    fees += Math.round(cost / 1000);
    held = pick;
  }
  return {equity: cash + shares * close(days.length-1, held), fees};
}

async function verifyFactorResearch(page) {
  await page.getByLabel('因子名称').fill('验收价差因子');
  await page.getByLabel('Python 草稿').fill('def factor(closes, params):\n    return (closes[-1] - closes[0]) * params["scale"]');
  await page.getByLabel('因子参数（JSON 对象）').fill('{"scale":2}');
  await page.getByText('用样本验证受限 Python', {exact: true}).click();
  await page.getByLabel('样本收盘价（JSON）').fill('[1000, 1040, 1020, 1100]');
  await page.getByRole('button', {name: '运行样本验证'}).click();
  await page.getByRole('status').filter({hasText: '样本输出 200'}).waitFor();
  await page.getByRole('button', {name: '保存因子草稿'}).click();
  await page.getByText('已保存 验收价差因子 · v1', {exact: true}).waitFor();

  await page.getByLabel('截面日期').fill(days[3]);
  await page.getByLabel('截面观察时点').selectOption('close');
  const firstFactor = page.locator('.research-component').first();
  await firstFactor.getByLabel('因子回看期（交易日）').fill('3');
  await firstFactor.getByLabel('相对权重').fill('3');
  await pickFactor(page, '验收价差因子 · v1', '自定义因子');
  const secondFactor = page.locator('.research-component').nth(1);
  await secondFactor.getByLabel('因子回看期（交易日）').fill('1');
  await secondFactor.getByLabel('排序方向').selectOption('low');
  await page.getByLabel('计算远期收益与 IC / RankIC').check();
  await page.getByLabel('远期跨度（交易日）').fill('1');
  const compute = page.getByRole('button', {name: '计算因子组合'});
  await compute.click();
  const result = factorResults(page);
  await result.getByRole('status').filter({hasText: '已评分 20 / 21'}).waitFor();
  const evaluation = result.getByLabel('截面评价');
  assert.deepEqual(await evaluation.locator('strong').allTextContents(), ['-1', '-1', '20', `${days[3]} 至 ${days[4]}`]);
  const leading = result.locator('tr[data-row-key="SH.600000"]');
  assert.deepEqual(await leading.getByRole('cell').allTextContents(), [symbol(0), '1.00%', '20', '0.5', '-0.99%']);
  await page.getByLabel('缺失处理').selectOption('neutral');
  await compute.click();
  await result.getByRole('status').filter({hasText: '已评分 21 / 21'}).waitFor();
  await result.getByTitle('3', {exact: true}).click();
  const partial = result.locator(`tr[data-row-key="${symbol(20)}"]`);
  assert.deepEqual(await partial.getByRole('cell').allTextContents(), [symbol(20), '—', '0', '0.0125', '0.00%']);
  console.log('Verified saved Python factor, directional weights, coverage and IC in Edge.');
  return {completeCoverage: '20/21', neutralCoverage: '21/21', score: 0.5, ic: -1, rankIc: -1};
}

async function verifyHistoricalData(page, {nav, choose, done}) {
  await nav('数据中心');
  await page.getByRole('button', {name: /本地股票集合 · 21 只/}).click();
  await page.getByText('历史成分与公司行动', {exact: true}).click();
  await page.getByLabel('历史元数据（JSON）').fill(JSON.stringify({
    name: '验收历史版本', source: '浏览器验收虚构数据', coverage_start: days[0], coverage_end: days[29],
    universes: [{key: 'demo', name: '验收历史股票池', changes: [
      {effective_date: days[0], available_at: `${days[0]}T09:00:00+08:00`, members: [symbol(0)]},
      {effective_date: days[5], available_at: `${days[5]}T16:00:00+08:00`, members: [symbol(1)]},
    ]}],
    actions: [{symbol: symbol(0), ex_date: days[7], available_at: `${days[7]}T09:00:00+08:00`, cash_per_share_cents: 1}],
  }));
  await page.getByRole('button', {name: '上传历史元数据'}).click();
  await page.getByText(/已保存历史版本 验收历史版本/).waitFor();
  const metadataVersion = await page.getByLabel('已导入版本').inputValue();
  assert.match(metadataVersion, /^[0-9a-f]{64}$/);
  await page.getByLabel('查询日期').fill(days[5]);
  const search = page.getByRole('button', {name: '查询成分'});
  await page.getByLabel('查询时点').selectOption('open');
  await search.click();
  await page.getByRole('status').filter({hasText: `${days[5]}T09:25:00+08:00 · 共 1 只 · ${symbol(0)}`}).waitFor();
  await page.getByLabel('查询时点').selectOption('close');
  await search.click();
  await page.getByRole('status').filter({hasText: `${days[5]}T16:00:00+08:00 · 共 1 只 · ${symbol(1)}`}).waitFor();

  await page.getByRole('button', {name: '在因子研究中使用'}).click();
  await pickFactor(page, momentumName);
  await page.getByLabel('历史元数据版本').selectOption(metadataVersion);
  await page.getByLabel('截面日期').fill(days[7]);
  await page.getByLabel('因子回看期（交易日）').fill('1');
  const compute = page.getByRole('button', {name: '计算因子组合'});
  const weighted = factorResults(page);
  const adjusted = weighted.locator(`tr[data-row-key="${symbol(0)}"]`);
  await compute.click();
  await adjusted.waitFor();
  assert.deepEqual((await adjusted.getByRole('cell').allTextContents()).slice(0, 2), [symbol(0), '1.10%']);
  await page.getByLabel('历史股票池').selectOption('demo');
  await page.getByLabel('截面日期').fill(days[5]);
  await compute.click();
  await weighted.getByRole('status').filter({hasText: '已评分 1 / 1'}).waitFor();
  await weighted.locator(`tr[data-row-key="${symbol(1)}"]`).waitFor();
  assert.equal(await adjusted.count(), 0);

  await nav('回测中心');
  await page.getByLabel('数据来源').selectOption('local');
  await page.getByText(/当前使用：本地 CSV/).waitFor();
  await choose('验收等权');
  await page.getByLabel('开始日期').fill(days[4]);
  await page.getByLabel('结束日期').fill(days[7]);
  await page.getByLabel('比较基准').selectOption('cash');
  await page.getByLabel('历史元数据版本').selectOption(metadataVersion);
  await page.getByLabel('股票池范围').selectOption('historical');
  await page.getByLabel('历史股票池').selectOption('demo');
  await page.getByRole('button', {name: '开始回测'}).click();
  await done();
  const orderKeys = (await orderResults(page)).map(orderKey);
  assert.deepEqual(orderKeys.slice(0, 3), [
    [days[4], days[5], symbol(0), 'buy'],
    [days[5], days[6], symbol(0), 'sell'],
    [days[5], days[6], symbol(1), 'buy'],
  ]);
  console.log('Verified as-of membership, adjusted close momentum and historical universe orders.');
  return {openMember: symbol(0), closeMember: symbol(1), adjustedMomentum: '1.10%', orderKeys};
}

async function verifyAI(page, nav) {
  await nav('AI 工作台');
  const previewText = page.getByLabel('提示词预览');
  assert.match(await previewText.inputValue(), /请设计一个可复现的 A 股日频因子/);
  await page.getByLabel('补充信息（可选）').fill('这是浏览器验收的合成研究目标。');
  assert.match(await previewText.inputValue(), /这是浏览器验收的合成研究目标。/);
  await page.getByRole('button', {name: '复制提示词'}).click();
  await page.getByText('提示词已复制', {exact: true}).waitFor();
  assert.equal(await page.evaluate(() => window.copiedAcceptancePrompt), await previewText.inputValue());
  await page.getByRole('tab', {name: '研究助手'}).click();
  const question = page.getByLabel('问题');
  const preview = page.getByRole('button', {name: '预览发送内容'});
  const confirmation = page.getByLabel('发送确认');
  const cancelled = '这条草稿点取消。';
  await question.fill(cancelled);
  await preview.click();
  await confirmation.getByText(cancelled, {exact: true}).waitFor();
  await confirmation.getByRole('button', {name: '取消发送'}).click();
  const audit = page.getByRole('heading', {name: '最近的模型请求'}).locator('../..');
  await audit.getByText('已取消', {exact: true}).waitFor();
  await question.fill('解释因子研究中的 IC。');
  await preview.click();
  await confirmation.getByText('解释因子研究中的 IC。', {exact: true}).waitFor();
  await confirmation.getByRole('button', {name: '确认并发送'}).click();
  await page.getByText('验收响应：IC 衡量分数与远期收益的相关性。', {exact: true}).waitFor();
  await audit.getByText('已完成', {exact: true}).waitFor();
  assert.equal(await audit.locator('.audit-row').count(), 2);
  assert(!(await audit.innerText()).includes('解释因子研究中的 IC。'));
  console.log('Verified AI prompt preview, cancellation, approval and audit through a loopback model fixture.');
  return {copied: true, approved: 1, cancelled: 1};
}

async function verifyFinancialStrategy(page, {nav, choose, done}) {
  await nav('数据中心');
  await page.getByRole('button', {name: /本地股票集合 · 21 只/}).click();
  await page.getByText('财报与基本面数据', {exact: true}).click();
  const csv = [
    '每股收益,可用时间,证券代码,报告期,净资产收益率',
    `0.4,${days[0]}T09:00:00+08:00,${symbol(0)},2023-12-31,8`,
    `1,${days[0]}T09:00:00+08:00,${symbol(1)},2023-12-31,12`,
    `2,${days[7]}T16:00:00+08:00,${symbol(0)},2023-12-31,15`,
  ].join('\n');
  await page.getByLabel('财务 CSV 文件').setInputFiles({
    name: 'fictional-financial.csv', mimeType: 'text/csv', buffer: Buffer.from(csv),
  });
  await page.getByLabel('数据来源（可选）').fill('虚构验收报表');
  await page.getByRole('button', {name: '导入财务文件'}).click();
  await page.getByText(/已导入 3 条观测/).waitFor();
  await page.getByRole('button', {name: '设为回测数据'}).click();
  await page.getByRole('button', {name: '在因子研究中使用'}).click();
  const removeFactor = page.getByRole('button', {name: '移除此因子'});
  while (await removeFactor.count()) await removeFactor.first().click();
  await pickFactor(page, '每股收益', '财报与估值');
  const finance = () => page.getByLabel(/^财务数据版本/);
  const versionId = await finance().getByRole('option', {name: /虚构验收报表/}).getAttribute('value');
  assert.match(versionId, /^[0-9a-f]{64}$/);
  await finance().selectOption(versionId);
  await page.getByLabel('截面日期').fill(days[7]);
  const session = page.getByLabel('截面观察时点');
  const compute = page.getByRole('button', {name: '计算因子组合'});
  const eps = factorResults(page).locator(`tr[data-row-key="${symbol(0)}"]`).getByRole('cell').nth(1);
  await session.selectOption('open');
  await compute.click();
  await eps.waitFor();
  assert.equal(await eps.innerText(), '0.4');
  await session.selectOption('close');
  await compute.click();
  await eps.waitFor();
  assert.equal(await eps.innerText(), '2');
  await page.getByRole('button', {name: '用组合创建策略'}).click();
  await page.getByLabel('策略名称').fill('验收财报组合');
  await page.getByLabel('目标仓位（%）').fill('25');
  await page.getByLabel('持股数量').fill('1');
  await page.getByRole('button', {name: '保存策略'}).click();
  await page.getByText('验收财报组合 · v1', {exact: true}).waitFor();

  await nav('回测中心');
  await page.getByLabel('数据来源').selectOption('local');
  await page.getByText(/当前使用：本地 CSV/).waitFor();
  await choose('验收财报组合');
  await finance().selectOption(versionId);
  await page.getByLabel('开始日期').fill(days[6]);
  await page.getByLabel('结束日期').fill(days[8]);
  await page.getByLabel('比较基准').selectOption('cash');
  await page.getByLabel('滑点（基点，1 基点 = 0.01%）').fill('0');
  await page.getByLabel('手续费（%，买卖双向）').fill('0');
  await page.getByRole('button', {name: '开始回测'}).click();
  await done();
  const transitions = (await orderResults(page)).map(orderKey);
  assert.deepEqual(transitions, [
    [days[6], days[7], symbol(1), 'buy'],
    [days[7], days[8], symbol(1), 'sell'],
    [days[7], days[8], symbol(0), 'buy'],
  ]);
  console.log('Verified reordered CSV files, same-period financial revision at publication time, and saved factor-combination backtest.');
  return {epsPreOpen: 0.4, epsPostClose: 2, transitions};
}

async function verifyPaidData(page, nav) {
  await nav('数据中心');
  await page.getByRole('button', {name: /本地股票集合 · 21 只/}).click();
  await page.getByRole('button', {name: '数据接口', exact: true}).click();
  await page.getByLabel('接口数据').selectOption('daily_basic');
  const token = page.getByLabel('Tushare Pro Token', {exact: true});
  await token.fill('fixture-data-token-not-real');
  await page.getByLabel('接口证券代码').fill('600000.SH');
  await page.getByLabel('接口开始日期').fill(days[0]);
  await page.getByLabel('接口结束日期').fill(days[0]);
  await page.getByRole('button', {name: '获取并导入数据'}).click();
  await page.getByText(/已保存财务版本 .*1 条观测/).waitFor();
  assert.equal(await token.inputValue(), '');
  await page.getByText('财报与基本面数据', {exact: true}).click();
  await page.getByRole('cell', {name: 'Tushare Pro / daily_basic'}).waitFor();
  console.log('Verified paid data interface preserves an estimate version and clears the test token.');
}

async function verifyBroker(page, origin, nav) {
  await nav('模拟交易');
  await page.getByRole('heading', {name: '连接券商模拟账户'}).waitFor();
  assert.equal(await page.getByRole('button', {name: '离线演练', exact: true}).count(), 0);
  assert.equal((await page.request.get(origin + '/api/v1/paper/accounts')).status(), 404);
  assert.equal(await page.getByLabel('模拟接口').inputValue(), 'futu');
  await page.getByLabel('模拟接口').selectOption('alpaca');
  const key = 'FixturePaperKey01';
  const secret = 'fixture-paper-secret-not-real';
  await page.getByLabel('Paper Key ID').fill(key);
  await page.getByLabel('Paper Secret Key').fill(secret);
  await page.getByRole('button', {name: '连接模拟账户'}).click();
  await page.getByRole('heading', {name: '模拟限价订单'}).waitFor();
  assert(!(await page.locator('body').innerText()).includes(secret));
  await page.getByLabel('模拟证券代码').fill('AAPL');
  await page.getByLabel('数量（股）').fill('3');
  await page.getByLabel('限价（USD）').fill('120.25');
  await page.getByRole('button', {name: '核对模拟订单'}).click();
  const approval = page.getByLabel('确认模拟订单');
  await approval.getByText(/Alpaca Paper · 买入 AAPL 3 股 · 120.25 USD/).waitFor();
  const response = await page.request.get(origin + '/api/v1/broker-paper/state');
  assert.equal(response.status(), 200);
  assert(!(await response.text()).includes(secret));
  assert.deepEqual((await response.json()).orders, []);
  await approval.getByRole('button', {name: '确认提交模拟订单'}).click();
  await page.getByText(/券商已返回模拟订单/).waitFor();
  await page.getByRole('cell', {name: 'new', exact: true}).waitFor();
  await page.getByRole('button', {name: '撤销模拟单'}).click();
  await page.getByText('撤销此模拟订单？', {exact: true}).waitFor();
  await page.getByRole('button', {name: /^(确\s*定|OK)$/}).click();
  await page.getByRole('cell', {name: 'canceled', exact: true}).waitFor();
  console.log('Verified default broker interface, paper-only credentials, preview, submit and cancel through a local stub.');
  return {provider: 'alpaca', submitted: 1, cancelled: 1};
}

async function main() {
  const browser = await chromium.launch(process.env.QW_BROWSER_PATH
    ? {executablePath: process.env.QW_BROWSER_PATH} : {channel: 'msedge'});
  const page = await browser.newPage({locale: 'zh-CN'});
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', {value: {
      writeText: async text => {window.copiedAcceptancePrompt = text;},
    }});
  });
  page.setDefaultTimeout(12000);
  try {
    const errors = [];
    page.on('pageerror', e => {errors.push(e.message); console.error(e.message);});
    const nav = name => page.getByRole('navigation').getByRole('button', {name: new RegExp(name+'$')}).click();
    const button = name => page.locator('button').filter({hasText: name});
    const label = name => page.getByLabel(name);
    const done = () => page.getByRole('heading', {name: '运行详情 · 已完成'}).waitFor({timeout: 30000});
    const history = () => page.locator('.job-list button').first();
    const hash = async () => {
      const value = await page.locator('.hash-value').filter({hasText: '结果 SHA-256'}).textContent();
      return value.match(/[0-9a-f]{64}/)[0];
    };
    const origin = process.argv[2];
    await page.goto(origin);
    await verifyLogin(page, origin);
    await nav('数据中心');
    await label('本地 CSV 文件').setInputFiles(files);
    await page.getByText(/汇总成功：21 个文件，629 行/).waitFor();
    await page.getByRole('button', {name: /本地股票集合 · 21 只/}).click();
    const coverage = page.locator('.dataset-detail .ant-table-wrapper').first();
    for (let n = 0; n < 21; n++) {
      if (n && n % 10 === 0) await coverage.getByTitle(String(n/10+1), {exact: true}).click();
      const cells = coverage.getByRole('row').filter({hasText: symbol(n)}).getByRole('cell');
      assert.deepEqual(await cells.allTextContents(), [symbol(n), days[n === 20 ? 1 : 0], days[29], n === 20 ? '29' : '30']);
    }
    await button('在因子研究中使用').click();
    await pickFactor(page, momentumName);
    await page.getByLabel('因子回看期（交易日）').fill('3');
    await page.getByLabel('截面日期').fill(days[5]);
    const firstFactorRow = factorResults(page).locator(`tr[data-row-key="${symbol(0)}"]`);
    await button('计算因子组合').click();
    await firstFactorRow.getByRole('cell', {name: '1.00%', exact: true}).waitFor();
    await page.getByLabel('截面观察时点').selectOption('open');
    await button('计算因子组合').click();
    await firstFactorRow.getByRole('cell', {name: '-0.99%', exact: true}).waitFor();
    console.log('Verified per-security coverage and pre-open / close factor values.');
    const factors = await verifyFactorResearch(page);
    await nav('策略研究');
    await label('策略名称').fill('验收等权');
    await button('保存策略').click();
    await page.getByText('验收等权 · v1').waitFor();
    await label('策略名称').fill('验收动量');
    await label('选股规则').selectOption('momentum');
    await label('目标仓位（%）').fill('50');
    await label('回看交易日').fill('3');
    await label('持股数量').fill('1');
    await button('保存策略').click();
    await page.getByText('验收动量 · v1').waitFor();
    await nav('回测中心');
    await label('数据来源').selectOption('local');
    await page.getByText(/当前使用：本地 CSV/).waitFor();
    const choose = async name => {
      const select = label('已保存策略');
      await select.selectOption(await select.getByRole('option', {name: new RegExp(name)}).getAttribute('value'));
    };
    await choose('验收动量');
    await label('开始日期').fill(days[5]);
    await label('结束日期').fill(days[29]);
    await label('比较基准').selectOption(symbol(0));
    await label('滑点（基点，1 基点 = 0.01%）').fill('10');
    await label('手续费（%，买卖双向）').fill('0.1');
    await button('开始回测').click();
    await done();
    const firstId = await history().locator('code').textContent();
    const originalHash = await hash();
    const expected = expectedResult();
    console.log('Verified completion of saved momentum strategy', firstId);
    const summary = page.locator('.backtest-results');
    await summary.locator('.backtest-benchmark').getByText(/SH\.600000 买入持有/).waitFor();
    const amount = (expected.equity/100).toFixed(2);
    await summary.locator('.backtest-metrics').getByText((expected.equity/1000000).toFixed(2), {exact:true}).waitFor();
    const excess = ((expected.equity / 10000000 - 1.01) * 100).toFixed(2);
    await summary.getByText(`超额收益 ${excess} 个百分点`, {exact:true}).waitFor();
    await page.getByRole('img', {name:'完整回测区间的每日收盘净值'}).waitFor();
    const rawOrders = await orderResults(page);
    const firstOrder = orderCells(rawOrders[0]);
    assert.deepEqual(firstOrder, [days[5], days[6], symbol(0), 'buy', '4900', '10.12', '49.59', '已成交']);
    const fills = rawOrders.filter(order=>order.status==='filled').length;
    const totalFee = rawOrders.reduce((sum,order)=>sum+feeCents(order),0);
    assert.equal(fills, 47);
    assert.equal(totalFee, expected.fees);
    await summary.locator('.ant-table-wrapper').first().getByTitle('2', {exact:true}).click();
    await summary.locator(`tr[data-row-key="${days[29]}"]`).getByRole('cell').nth(5).getByText(symbol(1), {exact:true}).waitFor();
    await page.reload();
    await nav('回测中心');
    await history().click();
    await done();
    assert.equal(await hash(), originalHash);
    await button('按原配置重跑').click();
    await page.waitForFunction(old => document.querySelector('.job-list button.selected code')?.textContent &&
      document.querySelector('.job-list button.selected code').textContent !== old, firstId);
    await done();
    assert.equal(await hash(), originalHash);
    // An equal-weight run checks that the daily result can show more than 20 holdings.
    const replayId = await history().locator('code').textContent();
    await label('数据来源').selectOption('local');
    await choose('验收等权');
    await label('开始日期').fill(days[5]);
    await label('结束日期').fill(days[7]);
    await button('开始回测').click();
    await page.waitForFunction(old => document.querySelector('.job-list button.selected code')?.textContent &&
      document.querySelector('.job-list button.selected code').textContent !== old, replayId);
    await done();
    const holdings = summary.locator(`tr[data-row-key="${days[6]}"]`).getByRole('cell').nth(5);
    await holdings.getByText(symbol(20), {exact:true}).waitFor();

    await nav('策略研究');
    await label('策略名称').fill('验收受限策略');
    await label('选股规则').selectOption('python_subset');
    await label('仓位参数（%）').fill('25');
    await label('回看交易日').fill('2');
    await label('Python 策略代码').fill('def strategy(closes, params):\n    return {"SH.600000": params["target_weight"]} if len(closes["SH.600000"]) > params["lookback"] else {}');
    await button('保存策略').click();
    await page.getByText('验收受限策略 · v1').waitFor();
    await nav('回测中心');
    await label('数据来源').selectOption('local');
    await page.getByText(/当前使用：本地 CSV/).waitFor();
    await choose('验收受限策略');
    await label('开始日期').fill(days[5]);
    await label('结束日期').fill(days[7]);
    await label('比较基准').selectOption('cash');
    await label('滑点（基点，1 基点 = 0.01%）').fill('0');
    await label('手续费（%，买卖双向）').fill('0');
    await button('开始回测').click();
    await done();
    const pythonFirstOrder = orderCells((await orderResults(page))[0]);
    assert.deepEqual(pythonFirstOrder, [days[5], days[6], symbol(0), 'buy', '2400', '10.10', '0.00', '已成交']);
    console.log('Verified saved restricted strategy is selectable and executes through backtest worker.');

    const historical = await verifyHistoricalData(page, {nav, choose, done});
    const financial = await verifyFinancialStrategy(page, {nav, choose, done});
    await verifyPaidData(page, nav);
    const ai = await verifyAI(page, nav);
    const broker = await verifyBroker(page, origin, nav);
    await page.getByRole('button', {name: '工作台账户 admin'}).click();
    await page.getByRole('menuitem', {name: '退出登录'}).click();
    await page.getByRole('heading', {name: '登录量化工作台'}).waitFor();
    assert.equal((await page.request.get(origin + '/api/v1/datasets')).status(), 401);
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({browser:browser.version(), date:days[6], firstOrder, fills,
      totalFee:totalFee/100, finalEquity:amount, excessPercent:excess, resultHash:originalHash, additionalHolding:symbol(20),
      factors, pythonFirstOrder, historical, financial, ai, broker}));
  } catch (error) {
    console.error('Page at failure:', (await page.locator('body').innerText()).slice(-3500));
    throw error;
  } finally {
    await browser.close();
  }
}
main().catch(error => {console.error(error); process.exitCode = 1;});
