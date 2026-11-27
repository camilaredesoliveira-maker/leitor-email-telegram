"""
PASSO 2 - Testa a conexão com o Gmail e lista os 5 últimos assuntos.

Antes: preencha EMAIL_USER e EMAIL_APP_PASSWORD no .env.

    python passo2_gmail.py
"""
import imaplib
import os

from dotenv import load_dotenv

load_dotenv()
usuario = os.getenv("EMAIL_USER")
senha = (os.getenv("EMAIL_APP_PASSWORD") or "").replace(" ", "")

if not usuario or not senha:
    raise SystemExit("Preencha EMAIL_USER e EMAIL_APP_PASSWORD no arquivo .env")

try:
    imap = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=20)
    imap.login(usuario, senha)
    imap.select("INBOX", readonly=True)

    status, dados = imap.uid("SEARCH", None, "ALL")
    ultimos = dados[0].split()[-5:]
    print(f"Conectado! Mostrando os {len(ultimos)} últimos e-mails:\n")
    for uid in ultimos:
        _, resp = imap.uid("FETCH", uid.decode(), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
        print(resp[0][1].decode(errors="replace").strip(), "\n---")
    imap.logout()
except imaplib.IMAP4.error as erro:
    print("Login recusado. Confira a senha de app e o e-mail:", erro)
except OSError as erro:
    print("Problema de rede/conexão:", erro)
