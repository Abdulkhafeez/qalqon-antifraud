'use strict';
/* Демо-ролик пульта. Сначала запустите сервер, затем:
     npm i playwright && npx playwright install ffmpeg
     node demo/record-demo.cjs --rehearse   проверить все кнопки
     node demo/record-demo.cjs              записать demo/demo.webm
   Нужен установленный Google Chrome. Другой адрес сервера: QA_BASE_URL,
   темп пауз: DEMO_PACE=0.7. */
const {chromium} = require('playwright');
const fs = require('fs'), path = require('path');
const URL_ = process.env.QA_BASE_URL || 'http://localhost:8000';
const REHEARSAL = process.argv.includes('--rehearse');
const size = {width: 1280, height: 720};
const PACE = Number(process.env.DEMO_PACE || 1);  // 0.7 = ролик примерно на минуту
const wait = (p, ms) => p.waitForTimeout(REHEARSAL ? Math.min(ms, 700) : ms * PACE);

async function overlay(page) {
  await page.evaluate(() => {
    const c = document.createElement('div');
    c.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M5 3L19 12L12 13L9 20L5 3Z" fill="#fff" stroke="#000" stroke-width="1.5" stroke-linejoin="round"/></svg>';
    c.style.cssText = 'position:fixed;z-index:999999;pointer-events:none;left:640px;top:360px;filter:drop-shadow(1px 1px 2px #0006)';
    const b = document.createElement('div'); b.id = 'demo-subtitle';
    b.style.cssText = 'position:fixed;z-index:999998;bottom:18px;left:50%;transform:translateX(-50%);padding:11px 24px;border-radius:16px;background:#0d1626e6;color:#fff;font:600 19px system-ui;white-space:nowrap;opacity:0;transition:opacity .3s;pointer-events:none';
    document.body.append(c, b);
    document.addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; });
  });
}
async function say(page, text) {
  await page.evaluate(t => { const b = document.getElementById('demo-subtitle'); b.textContent = t || b.textContent; b.style.opacity = t ? 1 : 0; }, text);
  await wait(page, 900);
}
async function go(page, target, label, {click = true, pause = 1500} = {}) {
  const el = (typeof target === 'string' ? page.locator(target) : target).first();
  await el.waitFor({state: 'visible', timeout: 8000}).catch(() => { throw new Error(`не найдено: ${label}`); });
  await el.scrollIntoViewIfNeeded(); await wait(page, 300);
  const b = await el.boundingBox();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, {steps: 25}); await wait(page, 350);
  if (click) await el.click();
  console.log('OK', label); await wait(page, pause);
}
const scroll = async (page, top) => { await page.evaluate(t => scrollTo({top: t, behavior: 'smooth'}), top); await wait(page, 1800); };

(async () => {
  const browser = await chromium.launch({channel: 'chrome', headless: true});
  const ctx = await browser.newContext({viewport: size, locale: 'ru-RU', colorScheme: 'light', ...(REHEARSAL ? {} : {recordVideo: {dir: path.join(__dirname, 'raw'), size}})});
  const page = await ctx.newPage(); let failed = false;
  page.on('pageerror', e => { failed = true; console.error('ОШИБКА СТРАНИЦЫ', e.message); });
  try {
    await page.goto(URL_); await page.locator('#kpis .balance').waitFor(); await page.locator('#examples button').first().waitFor({state: 'attached'}); await overlay(page);
    if (!REHEARSAL) await page.screenshot({path: path.join(__dirname, 'still.png')});
    await say(page, 'Сколько денег увели мошенники');
    await go(page, '#kpis .balance', 'сумма', {click: false, pause: 2000});
    await go(page, '#levels', 'уровни риска', {click: false, pause: 1800});
    await say(page, 'Какие схемы нашла программа');
    await scroll(page, 560); await wait(page, 1500);
    await say(page, 'След денег: жертвы, дропы, счета обнала');
    await go(page, '[data-tab=net]', 'раздел «След денег»', {pause: 2000});
    await go(page, '.node.mule', 'дроп', {click: false, pause: 3000});
    await say(page, 'Операции и причина блокировки');
    await go(page, '[data-tab=ops]', 'раздел «Операции»', {pause: 2000});
    await go(page, '#table tr.go:nth-child(3) td.t', 'операция', {pause: 3200});
    await go(page, '#close', 'закрыть карточку');
    await say(page, 'Обычный перевод проходит сразу');
    await go(page, '[data-tab=check]', 'раздел «Проверить перевод»');
    const ex = n => page.locator('#examples button', {hasText: n});
    await go(page, ex('Обычный перевод'), 'пример: обычный', {pause: 2500});
    await say(page, 'Необычная сумма: просим подтвердить');
    await go(page, ex('Та же пара'), 'пример: необычная сумма', {pause: 2500});
    await say(page, 'Перевод дропу: блокируем и сообщаем в Click');
    await go(page, ex('Перевод дропу'), 'пример: дроп', {pause: 3000});
    await say(page, 'Клиент видит вопрос в приложении');
    await go(page, '[data-tab=click]', 'раздел Click', {pause: 2500});
    await go(page, '#phone .danger', 'заблокировать карту', {pause: 3000});
    await say(page, 'Три языка и тёмная тема');
    await go(page, '#theme', 'тёмная тема', {pause: 1600});
    await go(page, '#langs [data-lang=uz]', 'узбекский', {pause: 2000});
    await go(page, '#langs [data-lang=en]', 'английский', {pause: 2000});
    await go(page, '#langs [data-lang=ru]', 'русский', {pause: 900});
    await say(page, 'Поток операций: алерты приходят сами');
    await go(page, '#play', 'запустить поток', {pause: 7000});
    await go(page, '#play', 'остановить поток', {pause: 1500});
    await say(page, '');
  } catch (e) { failed = true; console.error('ОШИБКА', e.message); }
  const video = page.video(); await ctx.close();
  if (video && !failed) { fs.renameSync(await video.path(), path.join(__dirname, 'demo.webm')); console.log('Ролик: demo/demo.webm'); }
  await browser.close(); process.exit(failed ? 1 : 0);
})();
