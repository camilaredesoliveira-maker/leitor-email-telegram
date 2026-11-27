#!/usr/bin/env python3
"""
Leitor de E-mails Descartáveis no Telegram

O que eeste script faz, em uma frase:
    A cada X minutos ele olha a caixa de entrada do Gmail (via IMAP), decide
    se cada e-mail novo é "descartável" usando as regras do arquivo regras.yml
    e, se for, avisa no Telegram que você pode exluí-lo.

Fluxo (Gatilho -> Processamento -> Saída):
    1. GATILHO: agendamento a cada INTERVALO_MINUTOS
    2. PROCESSAMENTO: lê só CABEÇALHOS dos e-mails recentes e aplica as regras
    3. SAÍDA: envia mensagem formatada pela API do Telegram Bot

Uso:
    python leitor_email.py - roda continuamente
    python leitor_email.py --uma-vez # roda um ciclo e sai
"""

import argparse
import html
import imaplib
import json
import logging
import os
import time
import unicodedata
from datetime import datetime, timedelta
from email import message_from_bytes
from email.header import decode_header, make_header
from email.utils import parseaddr
from pathlib import Path

import requests
import schedule
import yaml
from dotenv import load_dotenv

# Constantes que raramente mudam
BASE_DIR = Path(__file__).resolve().parent
ARQUIVO_REGRAS = BASE_DIR / "regras.yml"
ARQUIVO_VISTOS = BASE_DIR / "vistos.json"   # memória: e-mails já processados
ARQUIVO_LOG = BASE_DIR / "monitor.log"

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
TIMEOUT_REDE = 20            # segundos; evita ficar preso se a rede cair
MAX_VISTOS = 2000            # limite da "memória" para o arquivo não crescer sem fim
FALHAS_PARA_ALERTAR = 3      # após N ciclos com erro, avisa no Telegram

MESES_IMAP = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Configuração: credenciais foram do código, vindas do .env
def carregar_config():
    """Lê as variáveis de ambiente e valida se nenhuma obrigatória está faltando."""
    load_dotenv(BASE_DIR / ".env")  # carrega o arquivo .env para os.environ

    obrigatorias = ["EMAIL_USER", "EMAIL_APP_PASSWORD",
                    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
    faltando = [nome for nome in obrigatorias if not os.getenv(nome)]
    if faltando:
        raise SystemExit(
            "Variáveis ausentes no .env: " + ", ".join(faltando)
            + "\nCopie o .env.example para .env e preencha."
        )

    return {
        "email_user": os.getenv("EMAIL_USER"),
        # O Google mostra a senha de app com espaços ("abcd efgh (+8)...")
        "email_senha": os.getenv("EMAIL_APP_PASSWORD").replace(" ", ""),
        "telegram_token": os.getenv("TELEGRAM_BOT_TOKEN"),
        "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID"),
        "intervalo_min": int(os.getenv("INTERVALO_MINUTOS", "5")),
        "dias_busca": int(os.getenv("DIAS_BUSCA", "1")),
        "max_avisos": int(os.getenv("MAX_AVISOS_POR_CICLO", "10")),
    }

# Estruturado em YAML
def normalizar(texto):
    """Minúsculas e sem acentos, para 'Promoção' casar com 'promocao'."""
    sem_acento = (unicodedata.normalize("NFKD", str(texto))
                  .encode("ascii", "ignore").decode("ascii"))
    return sem_acento.casefold()


def _lista_normalizada(valores):
    """Normaliza cada item da lista e descarta itens vazios (um item vazio
    casaria com tudo e marcaria todos os e-mails como descartáveis)."""
    return [normalizar(v) for v in (valores or []) if str(v).strip()]


def carregar_regras():
    """Lê o regras.yml e devolve um dicionário já normalizado."""
    with open(ARQUIVO_REGRAS, encoding="utf-8") as arquivo:
        bruto = yaml.safe_load(arquivo) or {}
    return {
        "remetentes_protegidos": _lista_normalizada(bruto.get("remetentes_protegidos")),
        "remetentes_inuteis": _lista_normalizada(bruto.get("remetentes_inuteis")),
        "palavras_chave_assunto": _lista_normalizada(bruto.get("palavras_chave_assunto")),
        "detectar_newsletter": bool(bruto.get("detectar_newsletter", False)),
    }


def avaliar_email(remetente_email, assunto, tem_unsubscribe, regras):
    """
    Decide se um e-mail é descartável.
    Devolve (True/False, motivo). A ORDEM das verificações importa:
    a lista de protegidos vem primeiro, para nunca avisar sobre algo importante.
    """
    remetente = normalizar(remetente_email)
    assunto_norm = normalizar(assunto)

    # 1) Protegidos: nunca são marcados como descartáveis
    for protegido in regras["remetentes_protegidos"]:
        if protegido in remetente:
            return False, None

    # 2) Remetente na lista de descartáveis
    for inutil in regras["remetentes_inuteis"]:
        if inutil in remetente:
            return True, f"remetente na lista de descartáveis ({inutil})"

    # 3) Palavra-chave no assunto
    for palavra in regras["palavras_chave_assunto"]:
        if palavra in assunto_norm:
            return True, f"palavra-chave no assunto ({palavra})"

    # 4) Cabeçalho List-Unsubscribe => quase sempre newsletter/propaganda
    if regras["detectar_newsletter"] and tem_unsubscribe:
        return True, "parece newsletter (tem opção de descadastrar)"

    return False, None

# Memória dos e-mails, assim evita avisar duas vezes
def carregar_vistos():
    try:
        with open(ARQUIVO_VISTOS, encoding="utf-8") as arquivo:
            return list(json.load(arquivo))
    except (FileNotFoundError, json.JSONDecodeError):
        return []  # primeira execução ou arquivo corrompido: começa do zero


def salvar_vistos(vistos):
    temporario = ARQUIVO_VISTOS.with_suffix(".tmp")
    with open(temporario, "w", encoding="utf-8") as arquivo:
        json.dump(vistos[-MAX_VISTOS:], arquivo)
    temporario.replace(ARQUIVO_VISTOS)  # troca atômica: não deixa arquivo pela metade

# Integração 1: Gmail via IMAP
def decodificar_cabecalho(valor):
    """Cabeçalhos com acento vêm codificados (=?UTF-8?B?...?=). Isto decodifica."""
    if not valor:
        return ""
    try:
        return str(make_header(decode_header(str(valor))))
    except Exception:  # cabeçalho malformado: melhor mostrar cru do que quebrar
        return str(valor)


def extrair_dados(cabecalho_bytes, uid):
    """Transforma os bytes do cabeçalho em um dicionário (dado estruturado)."""
    msg = message_from_bytes(cabecalho_bytes)
    nome, endereco = parseaddr(decodificar_cabecalho(msg.get("From")))
    message_id = (msg.get("Message-ID") or "").strip()
    return {
        "id": message_id or f"uid:{uid}",   # chave única para controle de duplicados
        "uid": uid,
        "remetente_nome": nome,
        "remetente_email": endereco,
        "assunto": decodificar_cabecalho(msg.get("Subject")) or "(sem assunto)",
        "tem_unsubscribe": msg.get("List-Unsubscribe") is not None,
    }


def conectar_imap(cfg):
    """Abre conexão segura. readonly=True garante que o script NÃO altera nada."""
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=TIMEOUT_REDE)
    imap.login(cfg["email_user"], cfg["email_senha"])
    imap.select("INBOX", readonly=True)
    return imap


def buscar_emails_recentes(imap, dias):
    """Busca os e-mails dos últimos N dias baixando apenas os cabeçalhos."""
    desde = datetime.now() - timedelta(days=dias)
    # O IMAP exige mês em inglês; montamos na mão para não depender do idioma do PC
    data_imap = f"{desde.day:02d}-{MESES_IMAP[desde.month - 1]}-{desde.year}"

    status, dados = imap.uid("SEARCH", None, "SINCE", data_imap)
    if status != "OK":
        raise RuntimeError("Busca IMAP falhou")

    emails = []
    for uid_bytes in dados[0].split():
        uid = uid_bytes.decode()
        # BODY.PEEK não marca o e-mail como lido
        status, resposta = imap.uid(
            "FETCH", uid,
            "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID LIST-UNSUBSCRIBE)])",
        )
        if status != "OK" or not resposta or not isinstance(resposta[0], tuple):
            continue
        emails.append(extrair_dados(resposta[0][1], uid))
    return emails

#Integração 2: Telegram Bot API
def formatar_aviso(email, motivo):
    esc = html.escape  # evita que "<" ou "&" no assunto quebrem o HTML do Telegram
    remetente = esc(f"{email['remetente_nome']} <{email['remetente_email']}>".strip())
    return (
        "🗑️ <b>Pode excluir este e-mail?</b>\n\n"
        f"<b>De:</b> {remetente}\n"
        f"<b>Assunto:</b> {esc(email['assunto'])}\n"
        f"<b>Motivo:</b> {esc(motivo)}"
    )


def enviar_telegram(cfg, texto):
    """
    Envia uma mensagem. Levanta exceção se algo der errado (REQUISITO 6),
    para quem chamou decidir o que fazer.
    """
    url = f"https://api.telegram.org/bot{cfg['telegram_token']}/sendMessage"
    resposta = requests.post(
        url,
        json={
            "chat_id": cfg["telegram_chat_id"],
            "text": texto,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=10,
    )
    if resposta.status_code != 200:          # 4xx (token/chat errado) ou 5xx (Telegram fora)
        raise RuntimeError(f"Telegram respondeu HTTP {resposta.status_code}")
    if not resposta.json().get("ok"):
        raise RuntimeError("Telegram recusou a mensagem")

# Um ciclo completo
def executar_ciclo(cfg, regras, estado):
    """
    Conecta, busca, avalia e avisa. Nunca deixa uma exceção de rede derrubar
    o programa: registra no log e tenta de novo no próximo ciclo.
    """
    logging.info("Iniciando ciclo...")
    try:
        imap = conectar_imap(cfg)
        try:
            emails = buscar_emails_recentes(imap, cfg["dias_busca"])
        finally:
            try:
                imap.logout()
            except Exception:
                pass
    except (imaplib.IMAP4.error, OSError, RuntimeError) as erro:
        # IMAP4.error = login recusado etc.; OSError cobre timeout/queda de rede/SSL
        _registrar_falha(cfg, estado, f"Falha no Gmail: {type(erro).__name__}: {erro}")
        return

    vistos = carregar_vistos()
    novos = [e for e in emails if e["id"] not in vistos]
    logging.info("%d e-mails na janela, %d novos.", len(emails), len(novos))

    a_avisar = []
    for email in novos:
        descartavel, motivo = avaliar_email(
            email["remetente_email"], email["assunto"], email["tem_unsubscribe"], regras)
        if descartavel:
            a_avisar.append((email, motivo))
        else:
            vistos.append(email["id"])   # já avaliado e não é descartável

    limite = cfg["max_avisos"]
    try:
        for email, motivo in a_avisar[:limite]:
            enviar_telegram(cfg, formatar_aviso(email, motivo))
            vistos.append(email["id"])   # só marca como visto DEPOIS de enviar com sucesso
            logging.info("Aviso enviado: %s", email["assunto"])

        excedentes = a_avisar[limite:]
        if excedentes:                   # evita "metralhadora" de mensagens
            enviar_telegram(cfg, f"📬 Mais {len(excedentes)} e-mails descartáveis chegaram.")
            vistos.extend(e["id"] for e, _ in excedentes)
    except (requests.RequestException, RuntimeError) as erro:
        # Não imprimimos 'erro' inteiro: mensagens do requests incluem a URL (com o token!)
        _registrar_falha(cfg, estado, f"Falha no Telegram: {type(erro).__name__}", avisar=False)
        salvar_vistos(vistos)
        return

    salvar_vistos(vistos)
    estado["falhas"] = 0
    logging.info("Ciclo concluído.")


def _registrar_falha(cfg, estado, mensagem, avisar=True):
    estado["falhas"] += 1
    logging.error("%s (falhas seguidas: %d)", mensagem, estado["falhas"])
    if avisar and estado["falhas"] == FALHAS_PARA_ALERTAR:
        try:
            enviar_telegram(cfg, f"⚠️ O monitor de e-mails falhou {FALHAS_PARA_ALERTAR} vezes seguidas. "
                                 "Confira o monitor.log.")
        except (requests.RequestException, RuntimeError):
            pass  # se nem o Telegram funciona, só o log registra


def _ciclo_seguro(cfg, regras, estado):
    """Última rede de proteção: erro inesperado é registrado, não derruba o loop."""
    try:
        executar_ciclo(cfg, regras, estado)
    except Exception:
        logging.exception("Erro inesperado no ciclo")

# Ponto de entrada
def main():
    parser = argparse.ArgumentParser(description="Monitor de e-mails descartáveis -> Telegram")
    parser.add_argument("--uma-vez", action="store_true",
                        help="executa um único ciclo e encerra")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[logging.FileHandler(ARQUIVO_LOG, encoding="utf-8"), logging.StreamHandler()],
    )

    cfg = carregar_config()
    regras = carregar_regras()
    estado = {"falhas": 0}

    _ciclo_seguro(cfg, regras, estado)          # roda já na partida
    if args.uma_vez:
        return

    schedule.every(cfg["intervalo_min"]).minutes.do(_ciclo_seguro, cfg, regras, estado)
    logging.info("Agendado a cada %d min. Ctrl+C para parar.", cfg["intervalo_min"])
    try:
        while True:
            schedule.run_pending()
            time.sleep(1)
    except KeyboardInterrupt:
        logging.info("Encerrado pelo usuário.")


if __name__ == "__main__":
    main()