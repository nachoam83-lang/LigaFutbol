// Prueba rápida: abre la app con datos reales del repo y falla si hay errores de JavaScript
// o si la pestaña Previsión no se pinta. Uso: node tests/smoke.js
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const ROOT = path.join(__dirname, '..');
const D = JSON.parse(fs.readFileSync(path.join(ROOT, 'datos_liga.json')));
const K = Object.keys(D.resultados).find(k => (D.resultados[k] || []).filter(p => p.ResultadoEquipoLocal > 0).length > 8);
const [dep, comp, cat, grp] = K.split('_');
const eq0 = D.clasificacion[K][0].NombreEquipo;
const EQ = [{ id: 1, nombre: 'Prueba', idDeporte: dep, idCompeticion: comp, nombreCompeticion: 'PRUEBA', idCategoria: cat, idGrupo: grp, equipoFavorito: eq0, escudoFavorito: '/static/logo.png' }];

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: 'block' });
  const page = await ctx.newPage();
  const fallos = [];
  page.on('pageerror', e => fallos.push('Error JS: ' + e.message));
  await ctx.route('**/*', async r => {
    const u = new URL(r.request().url());
    if (u.hostname !== 'app.test') return r.fulfill({ status: 200, contentType: 'text/html', body: '' });
    if (u.pathname === '/') return r.fulfill({ contentType: 'text/html', body: fs.readFileSync(path.join(ROOT, 'static/index.html')) });
    if (u.pathname.startsWith('/static/')) { const f = path.join(ROOT, u.pathname); return fs.existsSync(f) ? r.fulfill({ body: fs.readFileSync(f) }) : r.fulfill({ status: 404, body: '' }); }
    if (u.pathname.startsWith('/api/resultados/')) return r.fulfill({ json: D.resultados[K] });
    if (u.pathname.startsWith('/api/clasificacion/')) return r.fulfill({ json: D.clasificacion[K] });
    if (u.pathname.startsWith('/api/calendario/')) return r.fulfill({ json: { jornadas: [], jornada: { Enfrentamientos: D.resultados[K] } } });
    return r.fulfill({ json: {} });
  });
  await page.addInitScript(e => { localStorage.setItem('equipos_liga', JSON.stringify(e)); }, EQ);
  await page.goto('http://app.test/');
  await page.waitForTimeout(3000);
  const antes = await page.locator('#lista-agenda .mcard').count();
  await page.evaluate(() => { alternarOculto(0); });
  await page.waitForTimeout(800);
  const oculta = await page.locator('#lista-agenda .mcard').count();
  if (antes > 0 && oculta !== 0) fallos.push('Ocultar equipo: la agenda sigue mostrando partidos (' + oculta + ')');
  await page.evaluate(() => { alternarOculto(0); });
  await page.waitForTimeout(1500);
  const vuelve = await page.locator('#lista-agenda .mcard').count();
  if (vuelve !== antes) fallos.push('Mostrar equipo: no vuelve la agenda (' + vuelve + ' vs ' + antes + ')');
  await page.evaluate(() => irAEquipo(1, 'prevision'));
  await page.waitForTimeout(2500);
  const cards = await page.locator('.pv-card').count();
  if (cards < 3) fallos.push('Previsión: no se pintan las tarjetas de equipos (' + cards + ')');
  await page.evaluate(() => { pvMios('G'); pvObjetivo('3'); pvReset(); });
  await page.waitForTimeout(500);
  if (!(await page.locator('.pv-obj').count())) fallos.push('Previsión: falta la tarjeta «¿Qué necesito?»');
  for (const t of ['resultados', 'clasificacion', 'calendario']) {
    await page.evaluate(x => { try { cambiarTab(x); } catch (e) { throw new Error('cambiarTab ' + x + ': ' + e.message); } }, t).catch(e => fallos.push(e.message));
    await page.waitForTimeout(400);
  }
  await b.close();
  if (fallos.length) { console.error('❌ FALLOS:\n- ' + fallos.join('\n- ')); process.exit(1); }
  console.log('✅ Prueba superada: app carga, Previsión OK (' + cards + ' equipos), sin errores JS.');
})();
