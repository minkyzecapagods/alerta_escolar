"""Demonstra o cenário da seção 4.3.3 (Spec 6): docente lança G2 enquanto a secretaria
corrige faltas na MESMA linha de CURSA.
  A) controle: leitura + gravação da linha inteira, sem bloqueio  -> o G2 do docente se perde;
  B) função registrar_notas_faltas_periodo (FOR UPDATE + atualização só dos campos informados)
     -> as duas alterações sobrevivem, e a 2ª sessão espera a 1ª terminar.
Requer a carga feita (python -m src.carga). Restaura os valores originais ao final."""
import threading
import time

from src.db import conectar
from src.funcoes import registrar_notas_faltas_periodo

ID, DISC = 1, "MAT"
LER = "SELECT g1, g2, g3, faltas FROM cursa WHERE id_aluno=%s AND codigo_disciplina=%s"


def estado(c):
    return c.execute(LER, (ID, DISC)).fetchone()


with conectar() as base:
    orig = estado(base)
    print("estado original        :", orig)

    # ---- A) controle: duas sessões lêem a mesma versão e gravam a linha inteira
    docente, secretaria = conectar(), conectar()
    lido_docente, lido_secretaria = estado(docente), estado(secretaria)       # ambos lêem
    docente.execute("UPDATE cursa SET g1=%s,g2=15,g3=%s,faltas=%s WHERE id_aluno=%s AND codigo_disciplina=%s",
                    (lido_docente["g1"], lido_docente["g3"], lido_docente["faltas"], ID, DISC))
    secretaria.execute("UPDATE cursa SET g1=%s,g2=%s,g3=%s,faltas=9 WHERE id_aluno=%s AND codigo_disciplina=%s",
                       (lido_secretaria["g1"], lido_secretaria["g2"], lido_secretaria["g3"], ID, DISC))
    print("A) sem controle (g2=15 e faltas=9 eram esperados):", estado(base),
          " <- G2 do docente PERDIDO")
    docente.close(); secretaria.close()
    registrar_notas_faltas_periodo(base, ID, DISC, g1=orig["g1"], g2=orig["g2"], g3=orig["g3"],
                                   faltas=orig["faltas"])

    # ---- B) função real: a sessão 1 segura o bloqueio; a função da sessão 2 deve esperar
    s1 = conectar()
    resultado = {}

    def secretaria_corrige():
        t0 = time.time()
        with conectar() as c:
            registrar_notas_faltas_periodo(c, ID, DISC, faltas=9)
        resultado["espera_s"] = round(time.time() - t0, 2)

    with s1.transaction():
        s1.execute(LER + " FOR UPDATE", (ID, DISC))                           # docente trava a linha
        t = threading.Thread(target=secretaria_corrige)
        t.start()
        time.sleep(1.5)                                                        # sessão 2 fica bloqueada
        s1.execute("UPDATE cursa SET g2=15 WHERE id_aluno=%s AND codigo_disciplina=%s", (ID, DISC))
    t.join()                                                                   # COMMIT do docente libera a 2ª
    final = estado(base)
    print(f"B) com a função: {final}  | 2ª sessão esperou {resultado['espera_s']} s")
    assert final["g2"] == 15 and final["faltas"] == 9, "alguma alteração foi perdida!"
    print("   OK: g2=15 (docente) e faltas=9 (secretaria) preservados.")
    s1.close()
    registrar_notas_faltas_periodo(base, ID, DISC, g1=orig["g1"], g2=orig["g2"], g3=orig["g3"],
                                   faltas=orig["faltas"])
    print("restaurado             :", estado(base))
