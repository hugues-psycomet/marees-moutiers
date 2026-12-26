#!/usr/bin/env python3
"""Contrôle qualité (Playwright, Chromium), à lancer avant chaque publication.
Météo, webcam et compteur sont simulés ; l'heure aussi, pour couvrir été, hiver, matin, soir, minuit et changement d'heure.
Vérifie : 0 erreur JS · 0 débordement horizontal · 0 caractère illisible sur Android (U+202F/U+2009), y compris à l'affichage
· unités .nb jamais coupées · accueil sans défilement sur un téléphone courant · courbe, jours, réglages et vues utilisables.
Usage : python3 tools/validate.py [--shots DOSSIER]"""
import asyncio, sys, subprocess, time, pathlib, json, datetime, math
from playwright.async_api import async_playwright
root = pathlib.Path(__file__).resolve().parent.parent
shots = sys.argv[sys.argv.index('--shots')+1] if '--shots' in sys.argv else None
if shots: pathlib.Path(shots).mkdir(parents=True, exist_ok=True)
PORT = 8766
srv = subprocess.Popen([sys.executable,'-m','http.server',str(PORT),'--directory',str(root)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(0.8)
QUAND = {'ete-matin':'2027-07-17T09:50:00+02:00','ete-en-cours':'2027-07-17T17:50:00+02:00','ete-fin':'2027-07-17T23:40:00+02:00','apres-minuit':'2027-07-18T01:20:00+02:00',
         'hiver-soir':'2026-12-26T19:43:00+01:00','hiver-matin':'2027-01-08T08:10:00+01:00','heure-ete':'2027-03-26T12:00:00+01:00','heure-hiver':'2027-10-29T12:00:00+02:00'}
def meteo(ms, wd, ws):
    t0 = datetime.datetime.fromtimestamp(ms/1000-86400, datetime.UTC).replace(minute=0, second=0, microsecond=0)
    n = 24*11; T = [(t0+datetime.timedelta(hours=i)).strftime('%Y-%m-%dT%H:%M') for i in range(n)]
    return ({'hourly':{'time':T,'wind_speed_10m':[ws+4*math.sin(i/5) for i in range(n)],'wind_gusts_10m':[ws*1.4 for _ in T],'wind_direction_10m':[wd]*n,'temperature_2m':[21]*n,'precipitation':[0]*n,'uv_index':[5]*n}},
            {'hourly':{'time':T,'sea_surface_temperature':[19]*n,'wave_height':[.4]*n,'wave_period':[5]*n,'wave_direction':[270]*n}})
LIRE = """()=>{ const v=[...document.querySelectorAll('main')].find(m=>!m.hidden);
  const vis=e=>e.getClientRects().length>0;
  return {ov:document.documentElement.scrollWidth-innerWidth, sc:document.documentElement.scrollHeight-innerHeight,
    nb:[...v.querySelectorAll('.nb')].filter(vis).filter(e=>new Set([...e.getClientRects()].filter(r=>r.width>1).map(r=>Math.round(r.bottom/4))).size>1).map(e=>e.textContent),
    hors:[...v.querySelectorAll('button,a,output,.t1,.acc,.go,.cond,.coef,.s,small')].filter(vis).filter(e=>!e.closest('.days')).filter(e=>{const r=e.getBoundingClientRect(); return r.right>innerWidth+1||r.left<-3}).map(e=>e.textContent.slice(0,40)),
    tofu:/[\\u202f\\u2009]/.test(document.body.innerText), nan:/NaN|undefined|Invalid|null/.test(v.innerText)||/NaN|undefined/.test(v.innerHTML),
    titre:(document.querySelector('.heures')||{}).textContent, petits:[...v.querySelectorAll('button')].filter(vis).filter(b=>b.getBoundingClientRect().height<43.5&&!b.classList.contains('lien')).map(b=>b.textContent.slice(0,20)||b.getAttribute('aria-label')) } }"""
async def main():
    fails=[]; n=0
    async with async_playwright() as p:
        b = await p.chromium.launch()
        async def ouvrir(quand, act='baignade', th='light', w=390, h=844, wd=270, ws=20, off=False):
            ms=int(datetime.datetime.fromisoformat(QUAND[quand]).timestamp()*1000); f,m=meteo(ms,wd,ws)
            ctx=await b.new_context(viewport={'width':w,'height':h}, device_scale_factor=2, timezone_id='America/New_York', locale='fr-FR', is_mobile=True, has_touch=True)
            await ctx.add_init_script(f"if(!localStorage.getItem('moutiers-act')){{localStorage.setItem('moutiers-theme','{th}');localStorage.setItem('moutiers-act','{act}')}};(()=>{{const R=Date.now,o={ms}-R();Date.now=()=>R()+o}})()")
            async def route(r):
                u=r.request.url
                if 'localhost' in u: return await r.continue_()
                if off: return await r.abort()
                if '/hit' in u: return await r.fulfill(status=200,content_type='application/json',body='{"total":6398,"today":12}')
                if 'marine-api' in u: return await r.fulfill(status=200,content_type='application/json',body=json.dumps(m))
                if 'open-meteo' in u: return await r.fulfill(status=200,content_type='application/json',body=json.dumps(f))
                return await r.abort()
            await ctx.route('**/*',route)
            pg=await ctx.new_page(); pg.errs=[]; pg.on('pageerror',lambda e:pg.errs.append(str(e)))
            await pg.goto(f'http://localhost:{PORT}/index.html'); await pg.wait_for_timeout(700); return ctx,pg
        def juge(tag, r, pg, sansDefil=False):
            nonlocal n; n+=1; pb=[]
            if pg.errs: pb.append(('js',list(pg.errs))); pg.errs.clear()
            for k in ('nb','hors','petits'):
                if r[k]: pb.append((k,r[k]))
            if r['ov']>0: pb.append(('débordement',r['ov']))
            if r['tofu']: pb.append('caractère illisible Android')
            if r['nan']: pb.append('NaN/undefined')
            if sansDefil and r['sc']>0: pb.append(('accueil défile',r['sc']))
            if pb: fails.append((tag,pb))
        for quand in QUAND:
            for act in ('baignade','voile'):
                for w,h in ((390,844),(360,640),(320,568)) if quand in('ete-matin','hiver-soir') else ((390,664),):
                    for wd in (270,45):
                        ctx,pg=await ouvrir(quand,act,'dark' if wd==45 else 'light',w,h,wd)
                        tag=f'{quand}/{act}/{w}x{h}/vent{wd}'; r=await pg.evaluate(LIRE); juge(tag,r,pg,w>=390)
                        if shots: await pg.screenshot(path=f"{shots}/{tag.replace('/','_')}.png")
                        if w==390 and wd==270: print(tag,'|',r['titre'])
                        for j in range(1,10):   # chaque jour de la bande
                            await pg.evaluate(f"goDay({j})"); juge(tag+f'/jour{j}',await pg.evaluate(LIRE),pg)
                        for vue in ('plage','ten','set','method'):
                            await pg.evaluate(f"showView('{vue}')"); await pg.wait_for_timeout(60); juge(tag+'/'+vue,await pg.evaluate(LIRE),pg)
                        await ctx.close()
        # gestes
        ctx,pg=await ouvrir('ete-matin'); box=await pg.locator('#doigt').bounding_box(); dot="()=>+document.getElementById('scrubDot').getAttribute('cx')"
        x0=await pg.evaluate(dot); await pg.mouse.move(120,box['y']+90); await pg.mouse.down(); await pg.mouse.move(300,box['y']+90,steps=6); await pg.mouse.up(); x1=await pg.evaluate(dot)
        ok=[('glisser la courbe',abs(x1-300)<3 and x0!=x1), ('bouton Maintenant visible',await pg.locator('#scrubNow').is_visible())]
        await pg.click('#scrubNow'); ok.append(('retour à maintenant',abs(await pg.evaluate(dot)-x0)<1))
        await pg.focus('#scrubHour'); await pg.keyboard.press('ArrowRight'); await pg.keyboard.press('ArrowRight'); ok.append(('clavier',await pg.evaluate(dot)>x0))
        await pg.click('#tabTen'); await pg.locator('.jour').nth(4).click(); ok.append(('10 jours ouvre la courbe',await pg.locator('#view-main').is_visible() and await pg.evaluate('scrubDay')==4))
        await pg.click('#tabMain'); ok.append(('Marée ramène à aujourd’hui',await pg.evaluate('scrubDay')==0))
        await pg.click('#openSet'); t=await pg.evaluate("()=>document.querySelector('.heures').textContent"); plus=pg.locator('#reglages .regl').nth(3).locator('button').nth(1)
        for _ in range(3): await plus.click()
        await pg.wait_for_timeout(80); ok.append(('réglage eau +0,3',await pg.locator('#r_baignadeH').text_content()=='3,5\u00a0m' and await pg.evaluate("()=>document.querySelector('.heures').textContent")!=t))
        for i,(a,z) in enumerate(((5,'5\u00a0nds'),(6,'18\u00a0nds'))):
            await pg.locator('#reglages .regl').nth(a).locator('button').nth(1).click(); ok.append((f'réglage vent {i}',await pg.locator('#reglages output').nth(a).text_content()==z))
        await pg.click('#view-set .js-close'); await pg.click('[data-act=voile] >> nth=0'); h30=await pg.evaluate("()=>document.querySelector('.heures').textContent")
        ok.append(('dérive 30 cm = 3,4 m',await pg.evaluate("()=>derive()===30&&cfg.voile.hmin===3.4")))
        await pg.click('.js-derive'); await pg.click('[data-cm="100"]'); await pg.click('#feuille [data-dv="5"]'); await pg.wait_for_timeout(80)
        ok.append(('dérive 1 m 05 = 4,15 m, créneau raccourci',await pg.evaluate("()=>cfg.voile.hmin===4.15") and await pg.evaluate("()=>document.querySelector('.heures').textContent")!=h30))
        await pg.click('[data-nom=Laser]'); await pg.wait_for_timeout(80); ok.append(('Laser = 80 cm = 3,9 m, rappelé sur l’accueil',await pg.evaluate("()=>cfg.voile.hmin===3.9&&document.querySelector('.js-derive').textContent==='Laser 80\u00a0cm'")))
        if shots: await pg.screenshot(path=f'{shots}/derive.png')
        await pg.click('[data-cm="100"]'); await pg.click('#feuille [data-dv="5"]')
        await pg.click('#dvOk'); ok.append(('panneau dérive refermé',not await pg.locator('#feuille').is_visible())); await pg.click('#openSet'); ok.append(('dérive reprise dans les réglages',await pg.locator('#r_derive').text_content()=='105\u00a0cm'))
        await pg.click('[data-theme-choice=dark]'); await pg.reload(); await pg.wait_for_timeout(500)
        ok.append(('réglages et thème mémorisés',await pg.evaluate("()=>document.documentElement.dataset.theme==='dark'&&cfg.baignade.hmin===3.5"))); 
        await pg.click('#openSet'); await pg.click('[data-lire=infoCalcul]'); await pg.locator('#view-method .js-close').click(); ok.append(('Infos revient aux réglages',await pg.locator('#view-set').is_visible()))
        await pg.wait_for_timeout(900); ok.append(('compteur',('6\u00a0398 personnes' in await pg.locator('#communityLine').inner_text())))
        if pg.errs: fails.append(('gestes',pg.errs))
        await ctx.close()
        for act in ('baignade','voile'):
            ctx,pg=await ouvrir('ete-matin',act,off=True); await pg.wait_for_timeout(500); juge('hors-ligne/'+act,await pg.evaluate(LIRE),pg)
            ok.append((f'hors ligne {act}',await pg.evaluate("()=>/h/.test(document.querySelector('.heures').textContent)"))); await ctx.close()
        for nom,v in ok:
            print(('ok   ' if v else 'RATÉ ')+nom)
            if not v: fails.append((nom,'raté'))
        await b.close()
    for f in ('index.html','sw.js'):
        if any(c in (root/f).read_text(encoding='utf-8') for c in ('\u202f','\u2009')): fails.append((f,'caractère illisible Android'))
    print(n,'écrans contrôlés'); print('✅ tout est vert' if not fails else f'❌ {len(fails)} problèmes\n'+json.dumps(fails[:25],ensure_ascii=False,indent=1)); return bool(fails)
r=asyncio.run(main()); srv.terminate(); sys.exit(r)
