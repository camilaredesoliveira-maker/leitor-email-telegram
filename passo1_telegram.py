"""
PASSO 1 - Testa o bot do Telegram e descobre o seu chat_id.

Antes: coloque TELEGRAM_BOT_TOKEN no .env e mande qualquer mensagem para o seu bot
(abra o bot no Telegram e escreva "oi").

    python passo1_telegram.py
"""
import os

import requests
from dotenv import load_dotenv

load_dotenv()
token = os.getenv("TELEGRAM_BOT_TOKEN")
chat_id = os.getenv("TELEGRAM_CHAT_ID")

if not token:
    raise SystemExit("Preencha TELEGRAM_BOT_TOKEN no arquivo .env")

base = f"https://api.telegram.org/bot{token}"

try:
    # getUpdates devolve as mensagens que o bot recebeu; nelas aparece o chat_id
    resp = requests.get(f"{base}/getUpdates", timeout=10)
    resp.raise_for_status()
    atualizacoes = resp.json().get("result", [])
    ids = {u["message"]["chat"]["id"] for u in atualizacoes if "message" in u}
    print("chat_id(s) encontrado(s):", ids or "nenhum (mande 'oi' para o bot e rode de novo)")

    if chat_id:
        envio = requests.post(
            f"{base}/sendMessage",
            json={"chat_id": chat_id, "text": "✅ Bot funcionando!"},
            timeout=10,
        )
        print("Envio de teste:", "OK, olhe seu Telegram!" if envio.ok else f"falhou (HTTP {envio.status_code})")
except requests.RequestException as erro:
    # Não imprime 'erro' inteiro: a mensagem contém a URL, que contém o token.
    print("Erro de rede/HTTP:", type(erro).__name__)
