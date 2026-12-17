// Prueba de interfaz: guía numerada, menú lateral, Ajustes y modo administrador (sin XSS en el banner de avisos).
// Uso: node tests/interfaz.js
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const ROOT = path.join(__dirname, '..');

(async () => {
  const b = await chromium.launch();
  const fallos = [];
  async function abrir(admin, init) {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: 'block' });
    const page = await ctx.newPage();
    page.on('pageerror', e => fallos.push('Error JS: ' + e.message));
    page.on('dialog', d => { fallos.push('Se abrió un diálogo inesperado: ' + d.message()); d.dismiss(); });
    await page.exposeFunction('__pwned', () => fallos.push('XSS: se ejecutó código inyectado'));
    await ctx.route('**/*', async r => {
      const u = new URL(r.request().url());
      if (u.hostname !== 'app.test') return r.fulfill({ status: 200, contentType: 'text/html', body: '' });
      if (u.pathname === '/') return r.fulfill({ contentType: 'text/html', body: fs.readFileSync(path.join(ROOT, 'static/index.html')) });
      if (u.pathname.startsWith('/static/')) { const f = path.join(ROOT, u.pathname); return fs.existsSync(f) ? r.fulfill({ body: fs.readFileSync(f) }) : r.fulfill({ status: 404, body: '' }); }
      if (u.pathname === '/api/admin/pendientes') {
        if (!r.request().headers()['x-admin-pin']) return r.fulfill({ status: 403, json: { detail: 'Solo administrador' } });
        return r.fulfill({ json: { total: 1, avisos: [{ id: '1" onclick="__pwned()', detalles: { equipo: '<img src=x onerror="__pwned()">EQ', motivo: '<b id=inj>m</b><script>__pwned()</script>' } }] } });
      }
      return r.fulfill({ json: {} });
    });
    await page.addInitScript(a => { if (a) { localStorage.setItem('es_admin_liga', 'true'); localStorage.setItem('admin_pin', '1'); } }, admin);
    if (init) await page.addInitScript(init);
    await page.goto('http://app.test/');
    await page.waitForTimeout(2500);
    return { ctx, page };
  }

  // 1) Guía: todos los puntos numerados 1..N en orden
  let { ctx, page } = await abrir(false);
  await page.evaluate(() => abrirModalInfoApp());
  await page.waitForTimeout(400);
  const titulos = await page.$$eval('#modal-info-app h4', hs => hs.map(h => h.textContent.trim()));
  const nums = titulos.map(t => (t.match(/(?:^|\s)(\d+)\.\s/) || [])[1]).map(Number);
  if (titulos.length < 5 || nums.some((n, i) => n !== i + 1)) fallos.push('Guía: los puntos no están numerados 1..N en orden: ' + JSON.stringify(titulos));
  await page.evaluate(() => cerrarModalInfoApp());
  await page.evaluate(() => abrirAjustes());
  await page.waitForTimeout(500);
  if (!(await page.locator('#btn-guardar-ajustes').isVisible())) fallos.push('Ajustes: no se muestra el botón Guardar cambios');

  // 2) Registro de errores disponible y sin banner de administrador para un usuario normal
  const reg = await page.evaluate(() => typeof window.regErr === 'function' && Array.isArray(window.__errores));
  if (!reg) fallos.push('Falta el registro de errores (regErr)');
  const bannerVisible = await page.evaluate(() => { const e = document.getElementById('admin-banner-avisos'); return !!e && !e.classList.contains('hide'); });
  if (bannerVisible) fallos.push('El banner de administrador es visible para un usuario normal');
  await ctx.close();

  // 3) Modo administrador: el aviso malicioso se muestra como texto
  ({ ctx, page } = await abrir(true));
  const r = await page.evaluate(() => ({ txt: (document.getElementById('contenedor-avisos-admin') || {}).innerText || '', inj: !!document.getElementById('inj'), imgs: document.querySelectorAll('#contenedor-avisos-admin img').length }));
  if (!r.txt.includes('<img src=x')) fallos.push('Admin: el aviso no se muestra como texto');
  if (r.inj || r.imgs) fallos.push('Admin: el HTML del aviso se ha interpretado (XSS)');
  await ctx.close();

  // 4) Copias guardadas de equipos borrados: se limpian al abrir la app (no se acumulan en el almacenamiento del móvil)
  ({ ctx, page } = await abrir(false, () => {
    localStorage.setItem('equipos_liga', JSON.stringify([{ id: 1, nombre: 'X', idDeporte: '2', idCompeticion: '1', nombreCompeticion: 'P', idCategoria: '1', idGrupo: '1', equipoFavorito: 'A' }]));
    ['cache_res_1', 'cache_res_999', 'cache_cal_999', 'cache_clas_999', 'snapshot_v4_999'].forEach(k => localStorage.setItem(k, '[]'));
  }));
  const claves = await page.evaluate(() => Object.keys(localStorage).filter(k => /999$/.test(k)));
  const sigue = await page.evaluate(() => localStorage.getItem('cache_res_1') !== null);
  if (claves.length) fallos.push('Almacenamiento: quedan copias de un equipo borrado: ' + claves.join(','));
  if (!sigue) fallos.push('Almacenamiento: se borró la copia de un equipo que sí existe');
  await ctx.close();

  await b.close();
  if (fallos.length) { console.error('❌ FALLOS:\n- ' + fallos.join('\n- ')); process.exit(1); }
  console.log('✅ Interfaz OK: guía numerada, registro de errores y aviso de administrador sin XSS.');
})();
