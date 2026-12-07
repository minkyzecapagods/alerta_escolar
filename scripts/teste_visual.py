"""Roteiro de navegador (Playwright): percorre todos os perfis e abas, abre os pop-ups e grava capturas em /tmp/shots.
Pré-requisito: API no ar em :8000 e `pip install playwright && playwright install chromium`.
Uso: python scripts/teste_visual.py [largura altura tag]"""
import sys
from playwright.sync_api import sync_playwright
W,Hh=(int(sys.argv[1]),int(sys.argv[2])) if len(sys.argv)>2 else (1366,850); tag=sys.argv[3] if len(sys.argv)>3 else 'd'
erros=[]
def shot(pg,n): pg.wait_for_timeout(700); pg.screenshot(path=f"/tmp/shots/{tag}_{n}.png",full_page=(n.startswith("1") and not n.startswith("10") and not n.startswith("11") and not n.startswith("12") and not n.startswith("13")) or n in("06_coord_dash","09_coord_r8","10_psi","12_aluno1","05_prof_geral"))
with sync_playwright() as p:
    b=p.chromium.launch(); pg=b.new_page(viewport={"width":W,"height":Hh})
    pg.on("console",lambda m: erros.append(("console",m.text)) if m.type=="error" else None)
    pg.on("pageerror",lambda e: erros.append(("pageerror",str(e))))
    pg.on("requestfailed",lambda r: erros.append(("reqfail",r.url)))
    pg.on("response",lambda r: erros.append(("http%d"%r.status,r.url)) if r.status>=400 else None)
    def novo(): pg.goto("http://localhost:8000/"); pg.wait_for_selector(".perfil")
    novo(); shot(pg,"01_landing")
    # Professor
    pg.select_option("#p1e","GP"); pg.select_option("#p1d","MAT"); pg.click("text=Entrar >> nth=0"); pg.wait_for_selector("#lst table"); shot(pg,"02_prof_turma")
    pg.click("#lst tr.row >> nth=0"); pg.wait_for_selector(".pop table"); shot(pg,"03_prof_prontuario")
    pg.fill("#n2","7"); pg.fill("#nf","9"); pg.click("text=Gravar"); pg.wait_for_selector("#res .box"); shot(pg,"04_prof_gravou")
    pg.keyboard.press("Escape"); pg.click("#tabs span >> nth=1"); pg.wait_for_selector("#xc"); shot(pg,"05_prof_geral")
    # Coordenador
    novo(); pg.click("text=Entrar >> nth=1"); pg.wait_for_selector("#c1"); shot(pg,"06_coord_dash")
    pg.click("text=Abrir prontuário"); pg.wait_for_selector(".pop table"); pg.wait_for_selector("#rd"); shot(pg,"07_coord_prontuario")
    pg.click("text=Salvar"); pg.wait_for_selector("#res .box"); shot(pg,"08_coord_interv")
    pg.keyboard.press("Escape"); pg.click("#tabs span >> nth=1"); pg.wait_for_selector("#app table"); shot(pg,"09_coord_r8")
    # Psicólogo
    novo(); pg.click("text=Entrar >> nth=2"); pg.wait_for_selector("#xc"); shot(pg,"10_psi")
    pg.select_option("#fe","GP"); pg.wait_for_timeout(500); shot(pg,"11_psi_gp")
    # Aluno
    novo(); pg.fill("#p4i","1"); pg.click("text=Entrar >> nth=3"); pg.wait_for_selector("#ln"); shot(pg,"12_aluno1")
    novo(); pg.fill("#p4i","5"); pg.click("text=Entrar >> nth=3"); pg.wait_for_selector("#ln")
    if pg.locator("text=Requisitar apoio escolar").count(): pg.click("text=Requisitar apoio escolar"); pg.wait_for_selector("text=Apoio escolar já ativo")
    shot(pg,"13_aluno5")
    b.close()
print("ERROS:",erros or "nenhum")
